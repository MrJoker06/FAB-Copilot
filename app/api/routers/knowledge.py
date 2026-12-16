from fastapi import APIRouter, Depends, HTTPException, Query

from ...bootstrap.capability_catalog import tool_allowed
from ...knowledge.search_contracts import FactoryCatalogResponseError
from ...knowledge.search_registry import FactoryCatalogBackendError, FactorySearchBackendError
from .runtime import NamespaceProvider, RouterBundle


def create_router(deps: NamespaceProvider, current_document_user) -> RouterBundle:
    def governed(operation, *args):
        runtime = deps()
        user = runtime["current_principal"]()
        if user.authentication_scheme == "verified" and (
            "analyst" not in user.roles or not tool_allowed("search_knowledge", user)
        ):
            raise HTTPException(403, "无权检索知识资料")
        try:
            return runtime[operation](*args)
        except PermissionError:
            raise HTTPException(403, "资料访问未获授权") from None
        except TimeoutError:
            raise HTTPException(504, "知识服务响应超时") from None
        except (FactoryCatalogResponseError, FactoryCatalogBackendError, FactorySearchBackendError):
            raise HTTPException(503, "知识服务暂不可用") from None

    def knowledge_documents() -> list[dict]:
        return governed("list_knowledge_documents")

    def knowledge_document(chunk_id: int) -> dict:
        try:
            return governed("get_knowledge_document", chunk_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def retired():
        raise HTTPException(410, detail={
            "error_code": "PERSONAL_KNOWLEDGE_RETIRED",
            "message": "个人知识库已停用，原资料保留。请使用工厂知识、历史案例或聊天图片。",
            "retryable": False,
        })

    def historical_cases() -> list[dict]:
        return governed("list_historical_cases")

    def historical_case(case_id: str) -> dict:
        try:
            return governed("get_historical_case", case_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def rag_search(
        q: str = Query(min_length=2, max_length=500),
        limit: int = Query(6, ge=1, le=10),
        process_step: str | None = None,
        equipment_id: str | None = None,
        defect_type: str | None = None,
        source_type: list[str] | None = Query(None),
    ) -> dict:
        if source_type is not None and (set(source_type) - {"knowledge", "case"}
                                        or len(source_type) != len(set(source_type))):
            raise HTTPException(422, "请指定有效的工厂知识或历史案例来源")
        results = governed("search_knowledge", q, limit, process_step, equipment_id, defect_type, source_type)
        return {"query": q, "count": len(results), "results": results}

    router = APIRouter()
    router.add_api_route(
        "/api/knowledge/documents", knowledge_documents, methods=["GET"]
    )
    router.add_api_route(
        "/api/knowledge/chunks/{chunk_id}", knowledge_document, methods=["GET"]
    )
    # No multipart parser, file read, SSE loop or task submission before the tombstone.
    for route in ("/api/knowledge/personal/{retired_path:path}", "/api/knowledge/jobs/{job_id}"):
        router.add_api_route(route, retired, methods=["GET", "POST", "PATCH", "DELETE", "PUT"],
                             dependencies=[Depends(current_document_user)], include_in_schema=False)
    router.add_api_route("/api/cases", historical_cases, methods=["GET"])
    router.add_api_route("/api/cases/{case_id}", historical_case, methods=["GET"])
    router.add_api_route("/api/rag/search", rag_search, methods=["GET"])
    return RouterBundle(
        router,
        {
            "knowledge_documents": knowledge_documents,
            "knowledge_document": knowledge_document,
            "historical_cases": historical_cases,
            "historical_case": historical_case,
            "rag_search": rag_search,
        },
    )
