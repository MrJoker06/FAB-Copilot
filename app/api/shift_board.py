"""Explicit employee actions on the department handover board."""
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from ..conversation import shift_messages as board
from ..conversation.images import MAX_SIZE
from ..core.employee_directory import LoginProblem
from ..core.identity import current_principal

Operation = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")]
Kind = Literal["note", "handover", "incident", "notice"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Message(Input):
    operation_id: Operation
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)
    kind: Kind = "note"
    observed: datetime | None = None
    expires: datetime | None = None
    next_step: str = Field(default="", max_length=600)
    equipment: str = Field(default="", max_length=80)
    lot: str = Field(default="", max_length=80)


class Progress(Input):
    version: int = Field(gt=0, le=2147483647)


class Change(Progress):
    operation_id: Operation
    action: Literal["take", "release", "resolve", "reopen", "reply", "correct", "archive", "pin", "unpin"]
    body: str = Field(default="", max_length=4000)


def _private(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


def create_router():
    router = APIRouter(prefix="/api/shift-board", dependencies=[Depends(_private)])
    path = "/{department}/messages"

    @router.get("")
    def access():
        user = current_principal()
        areas = board.boards(user)
        current = user.main_department if user.main_department in areas else ""
        if getattr(user, "isolated_preview", False) and user.duty_department in areas:
            current = user.duty_department
        return {"departments": areas, "current": current,
                "managed": [d for d in areas if user.management.covers([d])],
                "actor": user.user_id if areas else ""}

    @router.get("/highlights")
    def highlights():
        return board.highlights(current_principal())

    @router.get(path)
    def listing(department: str, kind: Kind | None = None,
                status: Literal["unread", "pending", "claimed", "active", "mine", "resolved", "archived", "open"] | None = None,
                q: str = Query("", max_length=120), shift: Literal["day", "night", "unknown"] | None = None,
                start: date | None = None, end: date | None = None, equipment: str = Query("", max_length=80),
                lot: str = Query("", max_length=80), cursor: int = Query(0, ge=0, le=1000000),
                limit: int = Query(20, ge=1, le=50)):
        return board.list_messages(current_principal(), department, kind=kind, status=status, q=q, shift=shift,
                                   start=start, end=end, equipment=equipment, lot=lot, cursor=cursor, limit=limit)

    @router.post(path)
    def create(department: str, data: Message):
        return board.publish(current_principal(), department, data.operation_id, action="create",
                             body=data.body, create=data.model_dump(exclude={"operation_id", "body"}))

    @router.get(path + "/{key}")
    def details(department: str, key: str, cursor: int = Query(0, ge=0, le=2147483647),
                limit: int = Query(30, ge=1, le=50)):
        return board.detail(current_principal(), key, department, cursor=cursor, limit=limit)

    @router.post(path + "/{key}/events")
    def update(department: str, key: str, data: Change):
        return board.publish(current_principal(), department, key=key, **data.model_dump())

    @router.post(path + "/{key}/read")
    def read(department: str, key: str, data: Progress):
        return board.mark_read(current_principal(), key, department, data.version)

    @router.post(path + "/{key}/images")
    def attach(department: str, key: str, file: UploadFile, confirm_department: str = Form(),
               operation_id: str = Form(pattern=r"^[A-Za-z0-9_-]{8,80}$"), version: int = Form(gt=0)):
        user = current_principal()
        board.scope(user, department)
        if confirm_department != department:
            raise LoginProblem(422, "BOARD_CONFIRM", "请确认图片的共享部门。")
        return board.publish(user, department, operation_id, action="image", version=version, key=key,
                             image=(file.file.read(MAX_SIZE + 1), file.content_type))

    @router.get(path + "/{key}/images/{image_id}")
    def image(department: str, key: str, image_id: str):
        mime, data = board.read_image(current_principal(), key, department, image_id)
        return Response(data, media_type=mime, headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        })

    return router
