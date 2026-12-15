import asyncio
import json
import uuid

import httpx

from app.core.model_capabilities import thinking_settings, validated_controls
from app.model_gateway.api_formats import OLLAMA, endpoint_url
from app.model_gateway.compatibility import preview_reasoning_parameters
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from ..schemas import (
    AdminModelCapabilitiesRequest,
    ModelDiscoveryRequest,
    ReasoningPreviewRequest,
    AdminModelCredentialRequest,
    AdminModelPublishRequest,
    AdminModelStatusRequest,
    ResultStorageSettingsRequest,
)
from .runtime import NamespaceProvider, RouterBundle


def create_router(deps: NamespaceProvider, current_admin) -> RouterBundle:
    def _compatibility_failure_report(exc) -> dict:
        return {
            "status": "failed",
            "summary": exc.summary[:500],
            "category": exc.category,
            "retryable": bool(exc.retryable),
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        }

    def admin_overview(
        _: Annotated[str, Depends(current_admin)],
        hours: int = Query(24, ge=1, le=720),
        recent_limit: int = Query(30, ge=1, le=100),
    ) -> dict:
        runtime = deps()
        overview = runtime["admin_runtime_overview"](hours, recent_limit)
        overview["agent"] = runtime["monitoring_summary"](hours, recent_limit)
        overview["build"] = {
            "version": runtime["APP_VERSION"],
            "git_commit": runtime["GIT_COMMIT"],
        }
        try:
            overview["tool_result_storage"] = admin_result_storage(_)
        except HTTPException:
            overview["tool_result_storage"] = {"enabled":None,"state":"unavailable"}
        return overview

    def admin_result_storage(_: Annotated[str, Depends(current_admin)]) -> dict:
        try:
            return {"enabled": deps()["configured_result_store"]().enabled(), "applies_to": "new_runs"}
        except Exception:  # noqa: BLE001 - configured backend details are private
            raise deps()["http_problem"](503, "RESULT_STORE_UNAVAILABLE", "结果存储设置当前不可用。", True) from None

    def admin_set_result_storage(request: ResultStorageSettingsRequest, _: Annotated[str, Depends(current_admin)]) -> dict:
        try:
            deps()["configured_result_store"]().set_enabled(request.enabled)
        except Exception:  # noqa: BLE001 - report persistence failure without connection details
            raise deps()["http_problem"](503, "RESULT_STORE_UNAVAILABLE", "结果存储设置未能保存。", True) from None
        return {"enabled": request.enabled, "applies_to": "new_runs"}

    def admin_models(_: Annotated[str, Depends(current_admin)]) -> list[dict]:
        return deps()["list_models"](include_retired=True)

    def reasoning_preview(request: ReasoningPreviewRequest, _: Annotated[str, Depends(current_admin)]):
        caps = request.model_dump(exclude_none=True)
        settings = thinking_settings({**caps, "thinking_controls": None}, provider=request.provider, provider_model=request.provider_model)
        if request.thinking_controls is not None:
            try:
                validated_controls(request.thinking_controls, request.api_format, settings["dialect"])
            except ValueError as exc:
                raise deps()["http_problem"](400, "MODEL_CONTROLS_INVALID", str(exc), False) from exc
            settings = thinking_settings(caps, provider=request.provider, provider_model=request.provider_model)
        return {level: preview_reasoning_parameters(request.api_format, request.provider, request.provider_model,
                settings["dialect"], request.thinking, level) for level in request.levels}

    async def discover_controls(request: ModelDiscoveryRequest, _: Annotated[str, Depends(current_admin)]):
        runtime = deps()
        base = request.base_url
        headers = {}
        if request.model_id:
            row = _admin_model(runtime, request.model_id)
            if not row or row["api_format"] != OLLAMA or row["base_url"] != base or row["provider_model"] != request.provider_model:
                raise runtime["http_problem"](400, "MODEL_DISCOVERY_INVALID", "已登记连接与能力读取目标不一致", False)
            key = runtime["resolve_model_api_key"](request.model_id, row["provider"], model_specific=True)
            if key:
                headers["Authorization"] = "Bearer " + key
        try:
            url = httpx.URL(endpoint_url(base, OLLAMA))
        except (ValueError, httpx.InvalidURL) as exc:
            raise runtime["http_problem"](400, "MODEL_DISCOVERY_INVALID", "模型服务地址格式不正确", False) from exc
        if not url.host or url.userinfo or url.query or url.fragment:
            raise runtime["http_problem"](400, "MODEL_DISCOVERY_INVALID", "请使用模型服务基础地址", False)
        url = url.copy_with(path=url.path.removesuffix("/chat") + "/show")
        try:
            async with asyncio.timeout(10), httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
                async with client.stream("POST", url, headers=headers, json={"model": request.provider_model}) as reply:
                    reply.raise_for_status()
                    data = bytearray()
                    async for chunk in reply.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > 2_000_000:
                            raise ValueError("response too large")
            document = json.loads(data)
            controls = document.get("thinking") if isinstance(document, dict) else None
            if controls is None:
                return {"controls": None}
            return {"controls": validated_controls(controls, OLLAMA, "openai")}
        except (TimeoutError, httpx.HTTPError, ValueError) as exc:
            raise runtime["http_problem"](422, "MODEL_DISCOVERY_FAILED", "读取失败或服务返回的思考能力格式不完整", False) from exc

    async def admin_publish_model(
        request: AdminModelPublishRequest,
        admin_user: Annotated[str, Depends(current_admin)],
    ) -> dict:
        runtime = deps()
        try:
            declaration = request.capabilities.model_dump(exclude_none=True)
            if request.api_format is not None:
                declaration["api_format"] = request.api_format
            model = runtime["publish_model"](
                request.model_id,
                request.display_name,
                request.provider,
                request.provider_model,
                request.base_url,
                declaration,
                admin_user,
            )
        except ValueError as exc:
            message = str(exc)
            raise runtime["http_problem"](
                409 if "已经存在" in message else 400,
                "MODEL_PUBLICATION_FAILED",
                message,
                False,
            ) from exc
        runtime["emit"](
            "model_published",
            f"model-{uuid.uuid4()}",
            status="success",
            model_id=model["model_id"],
            provider=model["provider"],
            provider_model=model["provider_model"],
            created_by=admin_user,
        )
        return model

    def admin_update_model_status(
        model_id: str,
        request: AdminModelStatusRequest,
        admin_user: Annotated[str, Depends(current_admin)],
    ) -> dict:
        runtime = deps()
        try:
            model = runtime["set_model_status"](model_id, request.status)
        except ValueError as exc:
            raise runtime["http_problem"](
                400, "MODEL_STATUS_UPDATE_FAILED", str(exc), False
            ) from exc
        runtime["emit"](
            "model_status_changed",
            f"model-{uuid.uuid4()}",
            status="success",
            model_id=model_id,
            model_status=request.status,
            changed_by=admin_user,
        )
        return model

    def admin_update_model_capabilities(
        model_id: str,
        request: AdminModelCapabilitiesRequest,
        admin_user: Annotated[str, Depends(current_admin)],
    ) -> dict:
        runtime = deps()
        try:
            declaration = request.model_dump(exclude_none=True)
            for key in ("deployment_context_tokens", "model_context_tokens", "reasoning_dialect"):
                if key in request.model_fields_set:
                    declaration[key] = getattr(request, key)
            model = runtime["update_model_capabilities"](model_id, declaration)
        except ValueError as exc:
            raise runtime["http_problem"](
                400, "MODEL_CAPABILITIES_UPDATE_FAILED", str(exc), False
            ) from exc
        runtime["emit"](
            "model_capabilities_updated",
            f"model-{uuid.uuid4()}",
            status="success",
            model_id=model_id,
            changed_by=admin_user,
        )
        return model

    def _admin_model(runtime, model_id: str) -> dict | None:
        return next(
            (
                item
                for item in runtime["list_models"](include_retired=True)
                if item["model_id"] == model_id
            ),
            None,
        )

    def admin_delete_model(
        model_id: str, admin_user: Annotated[str, Depends(current_admin)]
    ) -> dict:
        runtime = deps()
        model = _admin_model(runtime, model_id)
        if model is None:
            raise runtime["http_problem"](
                404, "MODEL_DELETE_FAILED", "模型不存在", False
            )
        if model["status"] == "published":
            published_count = sum(
                1
                for item in runtime["list_models"](include_retired=True)
                if item["status"] == "published"
            )
            if published_count <= 1:
                raise runtime["http_problem"](
                    400, "MODEL_DELETE_FAILED", "至少保留一个已发布模型", False
                )
        try:
            runtime["clear_stored_model_api_key"](model_id)
            deleted = runtime["delete_model"](model_id)
        except ValueError as exc:
            raise runtime["http_problem"](
                400, "MODEL_DELETE_FAILED", str(exc), False
            ) from exc
        runtime["emit"](
            "model_deleted",
            f"model-{uuid.uuid4()}",
            status="success",
            model_id=model_id,
            provider=model["provider"],
            model_status=model["status"],
            changed_by=admin_user,
        )
        return deleted

    def admin_set_model_credential(
        model_id: str,
        request: AdminModelCredentialRequest,
        admin_user: Annotated[str, Depends(current_admin)],
    ) -> dict:
        runtime = deps()
        if _admin_model(runtime, model_id) is None:
            raise runtime["http_problem"](
                404, "MODEL_CREDENTIAL_FAILED", "模型不存在", False
            )
        try:
            runtime["set_stored_model_api_key"](model_id, request.api_key)
            runtime["invalidate_model_compatibility"](model_id)
        except ValueError as exc:
            raise runtime["http_problem"](
                400, "MODEL_CREDENTIAL_FAILED", str(exc), False
            ) from exc
        model = _admin_model(runtime, model_id)
        runtime["emit"](
            "model_credential_updated",
            f"model-{uuid.uuid4()}",
            status="success",
            model_id=model_id,
            credential_source=model["credential_source"],
            changed_by=admin_user,
        )
        return model

    def admin_clear_model_credential(
        model_id: str, admin_user: Annotated[str, Depends(current_admin)]
    ) -> dict:
        runtime = deps()
        if _admin_model(runtime, model_id) is None:
            raise runtime["http_problem"](
                404, "MODEL_CREDENTIAL_FAILED", "模型不存在", False
            )
        try:
            removed = runtime["clear_stored_model_api_key"](model_id)
            if removed:
                runtime["invalidate_model_compatibility"](model_id)
        except ValueError as exc:
            raise runtime["http_problem"](
                400, "MODEL_CREDENTIAL_FAILED", str(exc), False
            ) from exc
        model = _admin_model(runtime, model_id)
        runtime["emit"](
            "model_credential_cleared",
            f"model-{uuid.uuid4()}",
            status="success",
            model_id=model_id,
            removed=bool(removed),
            credential_source=model["credential_source"],
            changed_by=admin_user,
        )
        return model

    async def admin_check_model_compatibility(
        model_id: str, admin_user: Annotated[str, Depends(current_admin)]
    ) -> dict:
        runtime = deps()
        row = _admin_model(runtime, model_id)
        if row is None:
            raise runtime["http_problem"](
                404, "MODEL_COMPATIBILITY_FAILED", "模型不存在", False
            )
        capabilities = row["capabilities"]
        try:
            report = await runtime["check_model_compatibility"](
                runtime["ModelConnection"](
                    row["provider"],
                    runtime["resolve_model_api_key"](model_id, row["provider"], model_specific=row["api_format"] != "openai_chat"),
                    row["base_url"],
                    row["provider_model"],
                    api_format=row["api_format"],
                ),
                capabilities,
            )
            model = runtime["save_model_compatibility_report"](model_id, report)
        except runtime["ModelCompatibilityError"] as exc:
            failed = runtime["_compatibility_failure_report"](exc)
            runtime["save_model_compatibility_report"](model_id, failed)
            runtime["emit"](
                "model_compatibility_checked",
                f"model-{uuid.uuid4()}",
                status="error",
                model_id=model_id,
                error_category=exc.category,
                retryable=exc.retryable,
                checked_by=admin_user,
            )
            raise runtime["http_problem"](
                422, "MODEL_COMPATIBILITY_FAILED", exc.summary, exc.retryable
            ) from exc
        except ValueError as exc:
            raise runtime["http_problem"](
                400, "MODEL_COMPATIBILITY_FAILED", str(exc), False
            ) from exc
        runtime["emit"](
            "model_compatibility_checked",
            f"model-{uuid.uuid4()}",
            status="success",
            model_id=model_id,
            checks=[item.get("name") for item in report.get("checks", [])],
            duration_ms=report.get("duration_ms"),
            checked_by=admin_user,
        )
        return model

    router = APIRouter()
    router.add_api_route("/api/admin/overview", admin_overview, methods=["GET"])
    router.add_api_route("/api/admin/tool-result-storage", admin_result_storage, methods=["GET"])
    router.add_api_route("/api/admin/tool-result-storage", admin_set_result_storage, methods=["PUT"])
    router.add_api_route("/api/admin/model-reasoning/preview", reasoning_preview, methods=["POST"])
    router.add_api_route("/api/admin/model-reasoning/discover", discover_controls, methods=["POST"])
    router.add_api_route("/api/admin/models", admin_models, methods=["GET"])
    router.add_api_route(
        "/api/admin/models", admin_publish_model, methods=["POST"], status_code=201
    )
    router.add_api_route(
        "/api/admin/models/{model_id}", admin_update_model_status, methods=["PATCH"]
    )
    router.add_api_route(
        "/api/admin/models/{model_id}", admin_delete_model, methods=["DELETE"]
    )
    router.add_api_route(
        "/api/admin/models/{model_id}/capabilities",
        admin_update_model_capabilities,
        methods=["PATCH"],
    )
    router.add_api_route(
        "/api/admin/models/{model_id}/compatibility-check",
        admin_check_model_compatibility,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/models/{model_id}/credential",
        admin_set_model_credential,
        methods=["PUT"],
    )
    router.add_api_route(
        "/api/admin/models/{model_id}/credential",
        admin_clear_model_credential,
        methods=["DELETE"],
    )
    return RouterBundle(
        router,
        {
            "_compatibility_failure_report": _compatibility_failure_report,
            "admin_overview": admin_overview,
            "admin_models": admin_models,
            "admin_publish_model": admin_publish_model,
            "admin_update_model_status": admin_update_model_status,
            "admin_delete_model": admin_delete_model,
            "admin_update_model_capabilities": admin_update_model_capabilities,
            "admin_check_model_compatibility": admin_check_model_compatibility,
            "admin_set_model_credential": admin_set_model_credential,
            "admin_clear_model_credential": admin_clear_model_credential,
        },
    )
