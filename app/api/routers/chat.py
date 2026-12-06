from __future__ import annotations

from contextlib import contextmanager
import logging
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from ..schemas import ChatRequest
from .runtime import NamespaceProvider, RouterBundle


@contextmanager
def postgres_request_claim(runtime, request):
    from ...bootstrap.conversation_access import employee, require_session

    if request.session_id and employee(runtime["current_principal"]()):
        require_session(request.session_id)
    if not request.session_id or not request.client_message_id:
        yield False
        return
    from ...core.settings import get_settings

    dsn = getattr(get_settings(), "agent_state_postgresql_dsn", "")
    if not dsn:
        yield False
        return
    from ...persistence.postgres_agent_state import claim_request, release_request

    holder = uuid4().hex
    claimed = claim_request(dsn, runtime["current_principal"](), request.session_id, request.client_message_id, holder)
    if claimed is False:
        raise runtime["http_problem"](409, "IDEMPOTENCY_CONFLICT", "此消息正在处理，请稍后重试。", True)
    try:
        yield bool(claimed)
    finally:
        if claimed:
            try:
                release_request(dsn, request.session_id, request.client_message_id, holder)
            except Exception:  # noqa: BLE001 - the lease expires without masking the completed response.
                logging.getLogger(__name__).warning("Agent request lease release failed")


def create_router(deps: NamespaceProvider) -> RouterBundle:
    async def chat(request: ChatRequest) -> dict:
        runtime = deps()
        with postgres_request_claim(runtime, request):
            return await runtime["_chat_service"].chat(request)

    async def chat_stream(request: ChatRequest) -> StreamingResponse:
        runtime = deps()
        claim = postgres_request_claim(runtime, request)
        claimed = claim.__enter__()
        try:
            response = runtime["_chat_stream_service"].chat_stream(request)
        except BaseException:
            claim.__exit__(None, None, None)
            raise
        if not claimed:
            claim.__exit__(None, None, None)
            return response
        iterator = response.body_iterator

        async def claimed_iterator():
            try:
                async for part in iterator:
                    yield part
            finally:
                claim.__exit__(None, None, None)

        response.body_iterator = claimed_iterator()
        return response

    router = APIRouter()
    router.add_api_route("/api/chat", chat, methods=["POST"])
    router.add_api_route("/api/chat/stream", chat_stream, methods=["POST"])
    return RouterBundle(router, {"chat": chat, "chat_stream": chat_stream})
