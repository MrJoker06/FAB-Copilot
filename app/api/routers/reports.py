from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response

from app.core.manufacturing_terms import PROCESS_STEP_PATTERN
from app.bootstrap import shift_checklist
from app.core.shift_schedule import CHECK_REFERENCE_PATTERN, SHIFT_TZ
from .runtime import NamespaceProvider, RouterBundle


def create_router(deps: NamespaceProvider) -> RouterBundle:
    def dashboard(start: str | None = None, end: str | None = None) -> dict:
        try:
            return deps()["report_bundle"](start, end)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def capability(
        process_step: str = Query("CVD", pattern=PROCESS_STEP_PATTERN),
        start: str | None = None,
        end: str | None = None,
    ) -> list[dict]:
        try:
            return deps()["process_capability"](start, end, process_step)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def duty_checklist(
        response: Response,
        role: Literal["PE", "EE"] | None = None,
        work_date: date | None = None,
        shift: Literal["day", "night"] = "day",
        as_of: datetime | None = None,
    ) -> dict:
        response.headers["Cache-Control"] = "private, no-store"
        principal = deps()["current_principal"]()
        roles = shift_checklist.allowed_roles(principal)
        if not roles:
            raise deps()["http_problem"](403, "CAPABILITY_DENIED", "当前身份无权查看开班检查", False)
        try:
            result = shift_checklist.checklist(
                principal, role or roles[0], work_date or datetime.now(SHIFT_TZ).date(), shift, as_of=as_of,
            )
        except shift_checklist.ChecklistError as exc:
            raise deps()["http_problem"](exc.status, exc.code, str(exc), exc.status == 503) from None
        return {**result, "available_roles": roles}

    router = APIRouter()
    @router.get("/api/reports/duty-check")
    def duty_check(response: Response, reference: str = Query(pattern=CHECK_REFERENCE_PATTERN, max_length=100)):
        response.headers["Cache-Control"] = "private, no-store"
        try:
            return shift_checklist.read_check(deps()["current_principal"](), reference)
        except shift_checklist.ChecklistError as exc:
            raise deps()["http_problem"](exc.status, exc.code, str(exc), exc.status == 503) from None

    router.add_api_route("/api/reports/duty-checklist", duty_checklist, methods=["GET"])
    router.add_api_route("/api/reports/dashboard", dashboard, methods=["GET"])
    router.add_api_route("/api/reports/capability", capability, methods=["GET"])
    return RouterBundle(router, {"dashboard": dashboard, "capability": capability})
