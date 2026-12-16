from __future__ import annotations

import re
from uuid import uuid4

import httpx

from app.bootstrap.shift_checklist import ChecklistError, read_check
from app.model_gateway.api_formats import FormatError
from app.model_gateway.context_window import ContextWindowExceeded, capture_context_usage

from ...bootstrap.duty_chat_skill import (
    ChatSkillRequest,
    DutySkillError,
    allowed_history,
    choose_chat_skill,
    require_skill,
)
from ...bootstrap.result_access_assembly import (
    filter_saved_history, retired_reference,
    history_access_claims,
    saved_answer_allowed,
)
from ...bootstrap.conversation_access import (
    UNKNOWN, current_turn, employee, message_claims, require_session,
    scoped_principal, start_turn, visible_history,
)
from ...conversation.images import read_image
from ...model_gateway.vision import VisionUnavailable, answer_image, check_image_budget
from ...core.lot_commonality_view import CREATE_TOOL, MEMBERS_TOOL, RECORDS_TOOL
from ...memory_system.ports import HistoryReader
from ...skills.policies.duty_reports import resolve_duty_date_reply, resolve_lookup_reply
from .analysis_attachment import analysis_references, attached_question


def _checklist_item(runtime, principal, reference):
    try:
        return read_check(principal, reference)
    except ChecklistError as exc:
        raise runtime["http_problem"](exc.status, exc.code, str(exc), exc.status == 503) from None


def authorized_question(runtime, request, principal):
    from ...bootstrap.department_chat import check_requested_scope

    check_requested_scope(request, principal, continuous=employee(principal))
    if ids := getattr(request, "attachment_ids", None):
        if not employee(principal) or principal.authentication_scheme != "verified":
            raise runtime["http_problem"](403, "IMAGE_DENIED", "请先用工号登录。", False)
        if request.session_id:
            require_session(request.session_id)
        for key in ids:
            read_image(principal, key, request.session_id, metadata_only=True, allow_draft=True)
        try:
            check_image_budget(principal, request.message, len(ids))
        except (VisionUnavailable, ContextWindowExceeded) as exc:
            raise runtime["http_problem"](exc.status, exc.code, str(exc), False) from None
        return request.message
    return attached_question(runtime, request, principal)


def seal_result(principal, result, user_message):
    if not employee(principal):
        return
    from ...bootstrap.result_access_assembly import _access_claims

    guard = current_turn()
    # The dispatcher journals actual tools before adoption. Also carry terminal citations,
    # including any source referenced by a model answer or a saved result page.
    evidence = {**result, "tool_result_page": None} if result.get("tool_result_page") else result
    citations = []
    for claim in _access_claims(evidence):
        if "tool" in claim:
            # Internal paging adopts the original source receipt inside the reader.
            if claim["tool"] != "read_tool_result" and not any(c.get("tool") == claim["tool"] for c in guard.claims):
                citations.append(UNKNOWN)
        elif "skill" not in claim:
            citations.append(claim)
    guard.used(*citations)
    result["access_basis"] = {"version": 1, "claims": list(guard.claims)}
    result["requested_scope"] = user_message["metadata"].get("requested_scope", {})


def persist_answer(runtime, principal, session_id, result, user_message, request, recorder):
    seal_result(principal, result, user_message)
    references = analysis_references(result, getattr(request, "analysis_ref", None))
    if references:
        result["analysis_refs"] = references
    result.update(session_id=session_id, request_id=runtime["current_request_id"](), client_message_id=request.client_message_id)
    user_id = user_message["message_id"] if user_message else None
    if employee(principal):
        from ...conversation.sessions import save_authorized_answer

        return save_authorized_answer(session_id, result, user_id, request.message, current_turn().check, recorder.complete)
    recorder.complete(result)
    message = runtime["append_message"](session_id, "assistant", result["answer"], result)
    runtime["record_agent_result"](session_id, message["message_id"], result, user_message_id=user_id, question=request.message)
    return message


async def run_chat_agent(runtime, request, principal, question, history, progress, **options):
    with capture_context_usage() as sample:
        result = await _run_chat_agent(runtime, request, principal, question, history, progress, **options)
        if sample:
            result["context_usage"] = sample.copy()
        return result


async def _run_chat_agent(runtime, request, principal, question, history, progress, **options):
    guard = current_turn() if employee(principal) else None
    if guard:
        guard.check()
    if re.search(r"个人知识库|我的知识库|(?:查|找|搜|读|参考|看|检索|使用|根据).{0,10}我(?:的|曾|之前|刚刚|已)?上传(?:的|过的)?(?:文件|文档|资料|记录)", request.message):
        text = "个人知识库已停用，原资料保留。可改查工厂知识或历史案例，图片请在聊天框单独添加。"
        if progress:
            await progress({"event": "answer_delta", "delta": text})
        return {"answer": text, "sources": [], "tool_trace": [], "usage": {},
                "mode": "knowledge_retired", "model": "local-rules"}
    if guard:
        if ids := getattr(request, "attachment_ids", None):
            images = [read_image(principal, key, options["session_id"]) for key in ids]
            return await answer_image(
                principal, images, request.message, thinking=options["thinking"],
                effort=options["thinking_effort"], dialect=options["thinking_dialect"],
                check=guard.check, progress=progress,
            )
        # Never forward a previous visual exchange to a text model, retriever or intent parser.
        history = [m for m in visible_history(history, principal)
                   if not (m.get('metadata') or {}).get('vision_turn')
                   and ((m.get('metadata') or {}).get('department_query') or {}).get('topic') != 'shift_board']
        from ...bootstrap.department_chat import resolve_turn

        if not any((request.tool_result_ref, request.duty_check_ref, request.analysis_ref)):
            decision = await resolve_turn(guard, request, principal, history, progress)
            if decision is not None:
                if request.skill_id:
                    decision["requested_skill_id"] = request.skill_id
                return decision
            guard.check()
            question = guard.question or question
        if request.duty_check_ref:
            guard.used({"duty_check": request.duty_check_ref})
        if request.analysis_ref:
            service = runtime["lot_commonality_service"]()
            stored = service.store_factory().load(principal=principal, analysis_ref=request.analysis_ref, now=service.clock())
            if principal.management is None:
                guard.tools = frozenset({MEMBERS_TOOL, RECORDS_TOOL})
            guard.used({"tool": CREATE_TOOL}, *stored.content.get("_chat_access", ()), {"analysis": request.analysis_ref})
        if history:
            if guard.departments:
                scoped = scoped_principal(principal, guard.departments)
                history = visible_history(history, scoped)
            guard.used(*(c for group in message_claims(history) for c in group))
    if reference := getattr(request, "duty_check_ref", None):
        check = _checklist_item(runtime, principal, reference)
        status = {
            "exception": "有待跟进事项", "clear": "已检查，无异常", "resolved": "所列事项已有关闭记录",
            "unavailable": "当前数据不足", "error": "来源读取失败",
        }[check["status"]]
        window = check["window"]
        lines = [
            f"**{check['title']}** · {status}",
            f"查询窗口：{window['start']} 至 {window['end']}。来源：{check['source']}。",
        ]
        if check.get("coverage_end"):
            lines.append(f"可核对记录截至 {check['coverage_end']}。")
        if check["count"] is not None:
            lines.append(f"记录数：{check['count']}。")
        lines.extend(
            f"- {row['object']} · {row['detail']}。{row.get('follow_up', '')}"
            for row in check["records"]
        )
        if any(word in request.message for word in ("下一步", "跟进", "怎么办", "怎么处理")):
            actions = [row["follow_up"] for row in check["records"] if row.get("follow_up")]
            if not actions:
                lines.append("此项来源未登记下一步处置，请核对相应 SOP。")
        elif any(word in request.message for word in ("为什么", "原因", "根因")):
            lines.append("开班记录仅描述已观察到的情况，单凭这条记录无法确定原因。")
        answer = "\n\n".join(lines)
        run_id = str(uuid4())
        await progress({"event": "run_started", "run_id": run_id, "message": "已读取开班检查项"})
        await progress({"event": "answer_delta", "delta": answer})
        return {"answer": answer, "run_id": run_id, "mode": "duty_checklist", "model": "local-rules",
                "tool_trace": [], "sources": [], "duty_check_ref": reference}
    trusted_history = filter_saved_history(principal, allowed_history(history, principal))
    if getattr(request, "tool_result_ref", None):
        return await runtime["run_agent"](question, trusted_history, progress, **options)
    if getattr(request, "analysis_ref", None):
        result = await runtime["run_agent"](question, trusted_history, progress, **options)
        if claims := history_access_claims(principal, trusted_history):
            result["context_access"] = claims
        return result
    subject = guard.subject(principal) if guard else principal
    skill = choose_chat_skill(question, getattr(request, "skill_id", None), subject, trusted_history)
    selection = ChatSkillRequest(subject, skill)
    with selection.activate():
        effective_question = (
            skill.question if skill else (
                resolve_duty_date_reply(question, trusted_history)
                or resolve_lookup_reply(question, trusted_history)
                or question
            )
        )
        result = await runtime["run_agent"](effective_question, trusted_history, progress, **options)
        if claims := history_access_claims(principal, trusted_history):
            result["context_access"] = claims
        if selection.selected is not None:
            result["skill_execution"] = selection.selected.metadata()
        if getattr(request, "skill_id", None):
            result["requested_skill_id"] = request.skill_id
        if guard and guard.departments:
            result["department_query"] = {"departments": list(guard.departments), "topic": "query", "status": "executed"}
        return result


class ChatService:
    def __init__(self, deps, history_reader: HistoryReader):
        self._deps = deps
        self._history_reader = history_reader

    def prepare_chat(self, request):
        runtime = self._deps()
        principal = runtime["current_principal"]()
        continuous = employee(principal)
        selected = getattr(request, "skill_id", None)
        duty_check_ref = getattr(request, "duty_check_ref", None)
        if duty_check_ref:
            _checklist_item(runtime, runtime["current_principal"](), duty_check_ref)
        if selected:
            try:
                require_skill(runtime["current_principal"](), selected)
            except DutySkillError as exc:
                raise runtime["http_problem"](exc.status, exc.code, str(exc), False) from None
        try:
            session = (
                runtime["create_session"](request.message[:50])
                if not request.session_id
                else runtime["get_session"](request.session_id)
            )
        except ValueError as exc:
            raise runtime["http_problem"](
                404, "SESSION_NOT_FOUND", str(exc), False
            ) from exc
        session_id = session["session_id"]
        if continuous:
            require_session(session_id)
        elif retired_reference(session.get('messages', [])):
            raise runtime['http_problem'](403, 'SESSION_READ_ONLY', '此对话含已停用的个人资料，已转为只读。', False)
        existing = runtime["client_message_content"](
            session_id, request.client_message_id
        )
        if existing is not None and existing != request.message:
            raise runtime["http_problem"](
                409, "IDEMPOTENCY_CONFLICT", "同一客户端消息编号不能用于不同内容", False
            )
        cached = runtime["cached_agent_result"](session_id, request.client_message_id)
        request_scope = {k: getattr(request, k, None) for k in ("skill_version", "query_departments", "equipment_id",
                                                                "analysis_ref", "tool_result_ref", "tool_result_cursor", "attachment_ids")
                         if getattr(request, k, None)}
        if cached:
            if continuous and cached.get("requested_scope", {}) != request_scope:
                raise runtime["http_problem"](409, "IDEMPOTENCY_CONFLICT", "同一客户端消息编号不能更改查询范围。", False)
            if cached.get("duty_check_ref") != duty_check_ref:
                raise runtime["http_problem"](409, "IDEMPOTENCY_CONFLICT", "同一客户端消息编号不能更改开班检查项。", False)
            if cached.get("requested_skill_id") != selected:
                raise runtime["http_problem"](409, "IDEMPOTENCY_CONFLICT", "同一客户端消息编号不能更改技能选择。", False)
            skill_execution = cached.get("skill_execution")
            if isinstance(skill_execution, dict):
                try:
                    require_skill(runtime["current_principal"](), skill_execution.get("id"))
                except DutySkillError as exc:
                    raise runtime["http_problem"](exc.status, exc.code, str(exc), False) from None
            if not saved_answer_allowed(runtime["current_principal"](), cached):
                raise runtime["http_problem"](403, "CAPABILITY_DENIED", "当前身份无法读取此前保存的回答。", False)
            return session_id, [], cached, None
        history = self._history_reader.read(session_id)
        attached = getattr(request, "analysis_ref", None)
        metadata = {"analysis_ref": attached} if attached else {}
        if continuous:
            metadata.update(access_basis={"version": 1, "claims": []}, requested_scope=request_scope)
        if getattr(request, "attachment_ids", None):
            metadata.update(attachment_ids=request.attachment_ids, vision_turn=True)
        if selected:
            metadata["requested_skill_id"] = selected
        if duty_check_ref:
            metadata["duty_check_ref"] = duty_check_ref
        message = runtime["append_message"](
            session_id,
            "user",
            request.message,
            metadata or None,
            client_message_id=request.client_message_id,
            **({"authorize": lambda: require_session(session_id)} if continuous else {}),
        )
        if message.get("duplicate") and (
            message.get("content", request.message) != request.message
            or (message.get("metadata") or {}).get("requested_skill_id") != selected
            or (message.get("metadata") or {}).get("duty_check_ref") != duty_check_ref
            or continuous and (message.get("metadata") or {}).get("requested_scope", {}) != request_scope
        ):
            raise runtime["http_problem"](409, "IDEMPOTENCY_CONFLICT", "同一客户端消息编号不能更改内容或技能。", False)
        if (
            message.get("duplicate")
            and history
            and history[-1].get("role") == "user"
            and history[-1].get("content") == request.message
        ):
            history = history[:-1]
        if continuous:
            start_turn(session_id, message)
        return session_id, history, None, message

    def validate_chat_model_capabilities(self, request):
        runtime = self._deps()
        principal = runtime["current_principal"]()
        config = runtime["public_user_model_config"](principal)
        thinking = config.get("thinking") if isinstance(config.get("thinking"), dict) else {}
        options = list(thinking.get("options") or [])
        selected_effort = request.thinking_effort
        if selected_effort is None:
            if not request.thinking:
                selected_effort = "off"
            else:
                configured = str(thinking.get("effort") or "off")
                # An explicit "thinking": true must not silently become "off"
                # merely because the model's default happens to be off.
                selected_effort = (
                    configured
                    if configured != "off" and configured in options
                    else next((value for value in options if value != "off"), "high")
                )
        if thinking.get("explicit_controls"):
            if request.thinking_effort is None and "thinking" not in request.model_fields_set:
                selected_effort = thinking["effort"]
            if options and selected_effort not in options:
                raise runtime["http_problem"](400, "MODEL_CAPABILITY_UNSUPPORTED", "该档位未向工程师开放", False)
        if selected_effort != "off" and selected_effort not in options:
            raise runtime["http_problem"](
                400,
                "MODEL_CAPABILITY_UNSUPPORTED",
                "当前模型不支持该思考档位",
                False,
            )
        if selected_effort != "off" and not config["capabilities"].get("thinking", False):
            raise runtime["http_problem"](
                400,
                "MODEL_CAPABILITY_UNSUPPORTED",
                "当前模型不支持 Thinking 请求",
                False,
            )
        return (
            principal,
            config["model"],
            selected_effort,
            str(thinking.get("dialect") or ""),
        )

    def model_status_error(self, exc: httpx.HTTPStatusError):
        status_code = exc.response.status_code
        detail = f"模型 API 返回 {status_code}"
        try:
            error = exc.response.json().get("error", {}).get("message")
            if error:
                detail += f": {str(error)[:300]}"
        except Exception:
            pass
        return detail, status_code == 429 or status_code >= 500

    async def chat(self, request):
        runtime = self._deps()
        validated = runtime["_validate_chat_model_capabilities"](request)
        if len(validated) == 2:
            principal, selected_model = validated
            thinking_effort, thinking_dialect = "off", ""
        else:
            principal, selected_model, thinking_effort, thinking_dialect = validated
        question = authorized_question(runtime, request, principal)
        session_id, history, cached, user_message = runtime["_prepare_chat"](request)
        if cached:
            cached["session_id"] = session_id
            cached["request_id"] = runtime["current_request_id"]()
            if employee(principal):
                require_session(session_id)
            return cached
        recorder = runtime["RunExecutionRecorder"](
            session_id,
            user_message["message_id"] if user_message else None,
            request.message,
            selected_model,
        )
        runtime["begin_agent_run"](
            principal, session_id, request.message, selected_model
        )
        try:
            async def observe(event):
                if employee(principal):
                    current_turn().check()
                await recorder.observe(event)

            result = await run_chat_agent(
                runtime, request, principal, question,
                history if employee(principal) else history or [item.model_dump() for item in request.history],
                observe,
                thinking=thinking_effort != "off",
                thinking_effort=thinking_effort,
                thinking_dialect=thinking_dialect,
                session_id=session_id,
                user_message_id=user_message["message_id"] if user_message else None,
                **({"result_ref": request.tool_result_ref, "result_cursor": request.tool_result_cursor} if request.tool_result_ref else {}),
            )
            message = persist_answer(runtime, principal, session_id, result, user_message, request, recorder)
            runtime["emit"](
                "agent_run_persisted",
                str(result.get("run_id") or session_id),
                session_id=session_id,
                user_message_id=user_message["message_id"] if user_message else None,
                assistant_message_id=message["message_id"],
            )
            runtime["finish_agent_run"](
                principal,
                "success",
                str(result.get("run_id") or ""),
                str(result.get("model") or selected_model),
            )
            if employee(principal):
                current_turn().check()
            return result
        except (DutySkillError, ContextWindowExceeded, FormatError) as exc:
            recorder.fail(str(exc))
            runtime["finish_agent_run"](principal, "error", model=selected_model, error=str(exc))
            raise runtime["http_problem"](exc.status, exc.code, str(exc), False) from None
        except httpx.HTTPStatusError as exc:
            recorder.fail(str(exc))
            runtime["finish_agent_run"](
                principal, "error", model=selected_model, error=str(exc)
            )
            detail, retryable = runtime["_model_status_error"](exc)
            raise runtime["http_problem"](
                502, "MODEL_UPSTREAM_ERROR", detail, retryable
            ) from exc
        except httpx.RequestError as exc:
            recorder.fail(str(exc))
            runtime["finish_agent_run"](
                principal, "error", model=selected_model, error=str(exc)
            )
            raise runtime["http_problem"](
                502, "MODEL_NETWORK_ERROR", f"无法连接模型 API: {exc}", True
            ) from exc
        except Exception as exc:
            recorder.fail(str(exc))
            runtime["finish_agent_run"](
                principal, "error", model=selected_model, error=str(exc)
            )
            if employee(principal):
                current_turn().check()
            raise
