"""Private chat images. Draft expiry is independent of knowledge ingestion."""
from __future__ import annotations

import io
import time
from uuid import uuid4

from ..core.employee_directory import LoginProblem
from ..core.storage_identity_ports import storage_identity_bindings

MAX_SIZE = 10 * 1024 * 1024
DRAFT_SECONDS = 86400


def normalize_image(data: bytes, mime: str):
    from PIL import Image, ImageOps, UnidentifiedImageError

    if len(data) > MAX_SIZE:
        raise LoginProblem(413, "IMAGE_SIZE", "单张图片不可超过 10 MiB。")
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as src:
            if (mime not in ("image/png", "image/jpeg") or Image.MIME[src.format] != mime
                    or getattr(src, "n_frames", 1) != 1 or src.width * src.height > 20_000_000):
                raise ValueError()
            src.verify()
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as src:
            src.load()
            image = ImageOps.exif_transpose(src)
            image.thumbnail((2048, 2048))
            image = image.convert("RGBA" if mime == "image/png" and
                                  ("A" in image.getbands() or "transparency" in image.info) else "RGB")
            image.info.clear()
            output = io.BytesIO()
            image.save(output, format=src.format, quality=93)
            if output.tell() > MAX_SIZE:
                raise LoginProblem(413, "IMAGE_SIZE", "图片处理后过大，请缩小图片。")
            return output.getvalue(), image.width, image.height
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError, UnidentifiedImageError):
        raise LoginProblem(422, "INVALID_IMAGE", "请上传有效的 PNG 或 JPEG 单张图片，最多 2,000 万像素。") from None


def _owner(principal):
    if principal.authentication_scheme != "verified" or not principal.tenant_id or not principal.user_id:
        raise LoginProblem(403, "IMAGE_DENIED", "请用本人工号登录后使用图片。")
    return principal.tenant_id, principal.user_id


def store_draft(principal, data, mime):
    owner = _owner(principal)
    content, width, height = normalize_image(data, mime)
    now, key = int(time.time()), "img_" + uuid4().hex
    with storage_identity_bindings().agent_session() as db:
        db.execute("DELETE FROM agent.chat_attachments WHERE session_id IS NULL AND created_at <= ?",
                   (now - DRAFT_SECONDS,))
        count = db.execute("SELECT count(*) FROM agent.chat_attachments WHERE tenant_id=? AND owner_user_id=? "
                           "AND session_id IS NULL", owner).fetchone()[0]
        if count >= 16:
            raise LoginProblem(409, "IMAGE_DRAFT_LIMIT", "临时图片过多，请先移除未发送图片或待草稿过期。")
        db.execute("INSERT INTO agent.chat_attachments "
                   "(attachment_id,tenant_id,owner_user_id,created_at,mime,width,height) VALUES (?,?,?,?,?,?,?)",
                   (key, *owner, now, mime, width, height))
        db.execute("INSERT INTO agent.chat_attachment_data (attachment_id,payload) VALUES (?,?)", (key, content))
        db.commit()
    return {"id": key, "width": width, "height": height, "expires_at": now + DRAFT_SECONDS}


def _missing():
    return LoginProblem(404, "IMAGE_NOT_FOUND", "图片已过期或不属于当前用户和会话。")


def erase_draft(principal, key):
    with storage_identity_bindings().agent_session() as db:
        row = db.execute("DELETE FROM agent.chat_attachments WHERE attachment_id=? AND tenant_id=? "
                         "AND owner_user_id=? AND session_id IS NULL RETURNING attachment_id",
                         (key, *_owner(principal))).fetchone()
        if not row:
            raise _missing()
        db.commit()


def read_image(principal, key, session_id, *, metadata_only=False, allow_draft=False):
    with storage_identity_bindings().agent_session() as db:
        row = db.execute("SELECT mime,session_id,created_at FROM agent.chat_attachments WHERE attachment_id=? "
                         "AND tenant_id=? AND owner_user_id=?", (key, *_owner(principal))).fetchone()
        if not row:
            raise _missing()
        if row["session_id"] is None:
            if not allow_draft or row["created_at"] <= int(time.time()) - DRAFT_SECONDS:
                raise _missing()
        elif row["session_id"] != session_id:
            raise _missing()
        if metadata_only:
            return
        data = db.execute("SELECT payload FROM agent.chat_attachment_data WHERE attachment_id=?", (key,)).fetchone()
        if not data:
            raise _missing()
        return row["mime"], bytes(data[0])


def bind_images(db, owner, session_id, message_id, keys):
    """Use the same transaction as append_message. Reuse is restricted to this session."""
    for key in keys:
        bound = db.execute(
            "UPDATE agent.chat_attachments SET session_id=?,message_id=COALESCE(message_id,?) "
            "WHERE attachment_id=? AND tenant_id=? AND owner_user_id=? "
            "AND (session_id=? OR (session_id IS NULL AND created_at>?)) RETURNING attachment_id",
            (session_id, message_id, key, *owner, session_id, int(time.time()) - DRAFT_SECONDS)
        ).fetchone()
        if not bound:
            raise _missing()
