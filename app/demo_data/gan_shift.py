"""Read a frozen GaN duty shift and its original observation time. Synthetic use only."""

import sqlite3
from contextlib import closing
from datetime import datetime, time, timedelta
from urllib.parse import quote

from ..core.settings import get_settings
from ..core.shift_schedule import SHIFT_TZ, ChecklistError, shift_window


def _scopes(principal, selection, settings):
    if principal.tenant_id != settings.enterprise_default_tenant_id:
        raise ChecklistError(403, "CAPABILITY_DENIED", "该身份不能读取此合成来源。")
    if principal.authentication_scheme == "demo":
        if selection not in (None, "all"):
            raise ChecklistError(403, "CAPABILITY_DENIED", "引用的部门范围已变化。")
        return "all", ()
    allowed = set(principal.modules) | set(principal.support_departments)
    requested = set(selection.split("-")) if selection else allowed
    if (
        principal.authentication_scheme != "verified"
        or not requested
        or not requested <= allowed
    ):
        raise ChecklistError(403, "CAPABILITY_DENIED", "引用的部门范围不可用。")
    return "-".join(sorted(requested)), tuple(sorted(requested))


def _local(t):
    return t.replace(tzinfo=SHIFT_TZ).isoformat(timespec="seconds")


def _row(obj, detail, when, follow_up=""):
    return {
        "object": obj,
        "detail": detail,
        "observed_at": _local(datetime.fromisoformat(when)),
        "follow_up": follow_up,
    }


def checklist(principal, role, day, shift, *, as_of=None, selection=None):
    settings = get_settings()
    if settings.enterprise_data_provider != "synthetic":
        raise ChecklistError(503, "SOURCE_UNAVAILABLE", "GaN 班次来源仅用于合成数据。")
    slug, modules = _scopes(principal, selection, settings)
    start, end = (d.replace(tzinfo=None) for d in shift_window(day, shift))
    previous = start - timedelta(hours=12)
    if as_of is not None and as_of.utcoffset() is None:
        raise ChecklistError(422, "VALIDATION_ERROR", "回看时间必须包含时区。")
    at = min(
        (as_of or datetime.now(SHIFT_TZ))
        .astimezone(SHIFT_TZ)
        .replace(tzinfo=None, microsecond=0),
        end,
    )
    uri = settings.manufacturing_database_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        if role == "EE":
            db.execute(
                "ATTACH DATABASE ? AS eq",
                (settings.equipment_database_path.resolve().as_uri() + "?mode=ro",),
            )
        db.execute("BEGIN")
        meta = db.execute("""SELECT start_date,generated_at,profile_id,end_date,seed FROM simulation_metadata WHERE
            profile_id='gan-duty-v2' AND classification='synthetic_non_production'""").fetchone()
        if meta is None:
            raise ChecklistError(
                503, "SOURCE_UNAVAILABLE", "需要已生成的 GaN 值班样本 v2。"
            )
        if role == "EE":
            cohort = [
                tuple(r)
                for r in db.execute(
                    "SELECT profile_id,start_date,end_date,seed FROM eq.gan_dataset"
                )
            ]
            if cohort != [
                (meta["profile_id"], meta["start_date"], meta["end_date"], meta["seed"])
            ]:
                raise ChecklistError(
                    503, "SOURCE_UNAVAILABLE", "设备记录与该制造样本不配套。"
                )
        first = datetime.combine(datetime.fromisoformat(meta[0]).date(), time.min)
        last = datetime.fromisoformat(meta[1])
        seen = min(at, last)
        scope = (
            " AND module IN (" + ",".join("?" for _ in modules) + ")" if modules else ""
        )

        def query(sql, *params):
            return db.execute(sql.replace("{scope}", scope), (*params, *modules))

        def holds(lo, hi, point, handover=False):
            # A release observed later must not affect the earlier status.
            start_filter = (
                ""
                if handover
                else " AND (h.held_at>=? OR h.released_at IS NULL OR h.released_at>=?)"
            )
            live_filter = (
                " AND (h.released_at IS NULL OR h.released_at>?)" if handover else ""
            )
            rows = query(
                """SELECT p.lot_id,p.equipment_id,h.held_at,h.action_taken,h.next_action,
                CASE WHEN h.released_at<=? AND h.released_at<? THEN h.released_at END AS released
                FROM gan_holds h JOIN process_runs p USING(run_id) JOIN gan_recipes g USING(recipe)
                WHERE h.held_at<? AND h.held_at<=?"""
                + start_filter
                + live_filter
                + " {scope} ORDER BY h.held_at,p.lot_id",
                point,
                hi,
                hi,
                point,
                *((point,) if handover else (lo, lo)),
            )
            return [
                dict(
                    _row(
                        r["lot_id"],
                        f"{r['equipment_id']} · {r['action_taken']} · "
                        + (
                            f"已于 {r['released']} 放行"
                            if r["released"]
                            else "截至观察时间未见放行记录"
                        ),
                        r["released"] or r["held_at"],
                        "" if r["released"] else "PE · " + r["next_action"],
                    ),
                    state="closed" if r["released"] else "open",
                )
                for r in rows
            ]

        def metrology(lo, hi, point):
            rows = query(
                """SELECT p.lot_id,p.equipment_id,p.measurement_name,p.measurement_unit,
                m.value,m.measured_at FROM gan_measurements m JOIN process_runs p USING(run_id)
                JOIN gan_recipes g USING(recipe) WHERE m.measured_at>=? AND m.measured_at<? AND m.measured_at<=?
                AND (m.value < p.spec_lsl OR m.value > p.spec_usl) {scope} ORDER BY m.measured_at""",
                lo,
                hi,
                point,
            )
            result = [
                _row(
                    r["lot_id"],
                    f"{r['equipment_id']} · {r['measurement_name']} 初测 {r['value']} "
                    f"{r['measurement_unit']}，超出该 Recipe 规格",
                    r["measured_at"],
                )
                for r in rows
            ]
            for r in query(
                """SELECT p.lot_id,p.measurement_unit,x.requested_at,x.due_at,
                CASE WHEN x.received_at<=? AND x.received_at<? THEN x.received_at END AS received,
                CASE WHEN x.received_at<=? AND x.received_at<? THEN x.value END AS reading
                FROM gan_rechecks x JOIN process_runs p USING(run_id) JOIN gan_recipes g USING(recipe)
                WHERE x.requested_at<? AND x.requested_at<=? AND (x.received_at IS NULL OR x.received_at>=?)
                {scope} ORDER BY x.requested_at""",
                point,
                hi,
                point,
                hi,
                hi,
                point,
                lo,
            ):
                received = r["received"]
                state = (
                    f"复测{'晚到' if received > r['due_at'] else '已回传'} · {r['reading']} {r['measurement_unit']}"
                    if received
                    else ("复测逾期未回传" if point >= r["due_at"] else "等待复测回传")
                )
                result.append(
                    _row(
                        r["lot_id"],
                        state,
                        received or r["requested_at"],
                        "" if received else "PE · 核对复测来源，不以零代替缺测",
                    )
                )
            return result

        def alarms(lo, hi, point):
            rows = query(
                """SELECT e.* FROM eq.equipment_events e WHERE e.event_type='Alarm'
                AND e.event_time>=? AND e.event_time<? AND e.event_time<=? AND EXISTS(
                SELECT 1 FROM process_runs p JOIN gan_recipes g USING(recipe)
                WHERE p.equipment_id=e.equipment_id {scope}) ORDER BY e.event_time""",
                lo,
                hi,
                point,
            )
            return [_row(r["equipment_id"], r["reason"], r["event_time"]) for r in rows]

        def pe_handover(lo, hi, point, *, handover):
            rows = holds(lo, hi, point, handover=handover)
            outstanding = query(
                """SELECT p.lot_id,x.requested_at,x.due_at FROM gan_rechecks x
                JOIN process_runs p USING(run_id) JOIN gan_recipes g USING(recipe)
                WHERE x.requested_at<? AND x.requested_at<=?
                AND (x.received_at IS NULL OR x.received_at>? OR x.received_at>=?) {scope}
                ORDER BY x.requested_at""",
                hi,
                point,
                point,
                hi,
            )
            for r in outstanding:
                rows.append(
                    _row(
                        r["lot_id"],
                        "独立复测逾期未回传"
                        if point >= r["due_at"]
                        else "等待独立复测",
                        r["requested_at"],
                        "PE · 核对复测回报并保留初测",
                    )
                )
            return sorted(rows, key=lambda r: r["observed_at"], reverse=True)

        def orders(lo, hi, point, handover=False):
            rows = query(
                """SELECT w.*,e.equipment_id,e.event_time,e.reason FROM eq.gan_workorder_events w
                JOIN eq.equipment_events e USING(event_id) WHERE e.event_time<? AND e.event_time<=?
                {scope} ORDER BY e.event_time""",
                hi,
                point,
            )
            rows = list(rows)
            if handover:
                latest = {r["ticket"]: r for r in rows}
                rows = [r for r in latest.values() if r["state"] != "closed"]
            else:
                earlier = {r["ticket"]: r for r in rows if r["event_time"] < lo}
                rows = [r for r in earlier.values() if r["state"] != "closed"] + [
                    r for r in rows if r["event_time"] >= lo
                ]
            return [
                dict(
                    _row(
                        r["ticket"],
                        f"{r['equipment_id']}/{r['chamber']} · {r['reason']} · 最近加工批 "
                        f"{r['related_lot']}（核查对象）",
                        r["event_time"],
                        r["next_action"],
                    ),
                    state=r["state"],
                )
                for r in rows
            ]

        specs = (
            [
                ("lots", "暂挂 / 重点 Lot", holds),
                ("metrology", "制程量测与复测", metrology),
            ]
            if role == "PE"
            else [("alarms", "设备报警", alarms), ("equipment", "设备处置记录", orders)]
        )
        specs.append(
            ("handover", "上一班未结事项", pe_handover if role == "PE" else orders)
        )
        checks = []
        for key, title, reader in specs:
            handover = key == "handover"
            lo, hi = (previous, start) if handover else (start, end)
            point = min(seen, hi)
            covered = (
                point >= max(first, lo) and lo < last and (not handover or at >= start)
            )
            window = {"start": _local(lo), "end": _local(hi)}
            rows = (
                reader(
                    lo.isoformat(),
                    hi.isoformat(),
                    point.isoformat(),
                    **({"handover": True} if handover else {}),
                )
                if covered
                else []
            )
            # An incomplete frozen source cannot establish a full-shift all clear.
            incomplete = lo < first or (last < hi and at > last)
            status = (
                "exception"
                if rows
                else ("unavailable" if not covered or incomplete else "clear")
            )
            if rows and key in {"lots", "equipment"}:
                states = {r["object"]: r["state"] for r in rows}
                if all(value == "closed" for value in states.values()):
                    status = "resolved"
            ref = f"{role}/{day}/{shift}/{key}/gan/{at:%Y%m%dT%H%M%S}/{slug}"
            checks.append(
                {
                    "id": key,
                    "title": title,
                    "reference": ref,
                    "status": status,
                    "source": "GaN 合成班次履历",
                    "count": len(rows) if status != "unavailable" else None,
                    "window": window,
                    "origin": "previous_shift" if handover else "current_shift",
                    "records": rows,
                    "updated_at": _local(point) if covered else None,
                    "coverage_end": _local(point) if covered else None,
                    "report_url": "/display_mock_data/reports/duty.html?ref="
                    + quote(ref, safe=""),
                }
            )
        return {
            "role": role,
            "work_date": day.isoformat(),
            "shift": shift,
            "data_mode": "synthetic",
            "replay_supported": True,
            "as_of": _local(seen),
            "snapshot_end": _local(last),
            "window": {"start": _local(start), "end": _local(end)},
            "checks": checks,
        }
