"""Images may be read only by their owner, with continuous authorization after sending."""
from fastapi import APIRouter, Response, UploadFile

from ..bootstrap.conversation_access import require_session
from ..conversation.images import MAX_SIZE, erase_draft, read_image, store_draft
from ..core.identity import current_principal


def create_router():
    router = APIRouter(prefix="/api/chat/attachments")

    @router.post("")
    def upload(file: UploadFile):
        return store_draft(current_principal(), file.file.read(MAX_SIZE + 1), file.content_type)

    @router.get("/{image_id}")
    def view(image_id: str, session_id: str | None = None):
        if session_id:
            require_session(session_id)
        mime, data = read_image(current_principal(), image_id, session_id, allow_draft=not session_id)
        return Response(data, media_type=mime, headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        })

    @router.delete("/{image_id}")
    def remove(image_id: str):
        erase_draft(current_principal(), image_id)
        return {"removed": True}

    return router
