"""Department handover records. Scope comes from employment, never a support grant."""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import uuid4

from ..core.employee_directory import LoginProblem, OPEN_DEPARTMENTS
from ..core.shift_schedule import SHIFT_TZ, shift_window
from ..core.storage_identity_ports import storage_identity_bindings
from .images import normalize_image


def now():
    return datetime.now(SHIFT_TZ)


def shift_at(instant):
    local = instant.astimezone(SHIFT_TZ)
    day = local.date()
    if os.getenv("FAB_SHIFT_BOARD_SCHEDULE") != "day-night":
        return day.isoformat(), "unknown"
    start, end = shift_window(day, "day")
    if local < start:
        day -= timedelta(days=1)
    return day.isoformat(), "day" if start <= local < end else "night"


def _deny():
    raise LoginProblem(403, "BOARD_DENIED", "当前身份不能访问或变更此部门留言。")


def _bad():
    raise LoginProblem(422, "BOARD_INVALID", "请检查留言内容、观察时间、下一步或操作说明。")


def _conflict():
    raise LoginProblem(409, "BOARD_CHANGED", "事项已变更或请求编号重复，请刷新后确认。")


def _missing():
    raise LoginProblem(404, "BOARD_NOT_FOUND", "留言或附件不存在。")


def _timestamp(value):
    if value.tzinfo is None:
        _bad()
    return value.astimezone(SHIFT_TZ).isoformat(timespec="microseconds")


def boards(user):
    if getattr(user, "authentication_scheme", None) != "verified" or not user.management:
        return []
    enabled = OPEN_DEPARTMENTS.intersection(
        item.strip() for item in os.getenv("FAB_SHIFT_BOARD_DEPARTMENTS", "").split(","))
    return sorted(d for d in enabled if d == user.main_department or user.management.covers([d]))


def scope(user, department=None, *, assistant=False):
    chosen = department or user.main_department
    if chosen not in boards(user) or (assistant and chosen != user.main_department):
        _deny()
    return chosen


@contextmanager
def _store(*, writing=False):
    with storage_identity_bindings().agent_session() as db:
        if writing and not getattr(db, "is_postgres", False):
            db.execute("BEGIN IMMEDIATE")
        yield db
        if writing:
            db.commit()


def _item(db, user, area, key, *, lock=False):
    row = db.execute(
        "SELECT * FROM agent.shift_messages WHERE id=? AND tenant=? AND department=?"
        + (" FOR UPDATE" if lock and getattr(db, "is_postgres", False) else ""),
        (key, user.tenant_id, area),
    ).fetchone()
    if not row:
        _missing()
    return dict(row)


def _public(row, current):
    result = dict(row)
    result.pop("tenant", None)
    result["expired"] = bool(result["expires"] and result["expires"] <= current)
    result["pinned"] = bool(result["pinned"]) and not result["expired"]
    return result


def list_messages(user, department=None, *, assistant=False, kind=None, status=None, q="", shift=None,
                  start=None, end=None, equipment="", lot="", cursor=0, limit=20, before=None, current_only=False):
    area = scope(user, department, assistant=assistant)
    moment = _timestamp(now())
    conditions = ["m.tenant=?", "m.department=?"]
    params = [user.user_id, user.tenant_id, area]
    if before:
        conditions.append("m.observed<?")
        params.append(_timestamp(before))
    if current_only:
        conditions.append("(m.expires='' OR m.expires>?)")
        params.append(moment)
    if kind:
        conditions.append("m.kind=?")
        params.append(kind)
    if status == "unread":
        conditions.append("m.status!='archived'")
        conditions.append("COALESCE(r.seq,0)<m.version")
    elif status == "active":
        conditions.append("m.status IN ('pending','claimed')")
    elif status == "mine":
        conditions.append("m.status='claimed' AND m.assignee=?")
        params.append(user.user_id)
    elif status:
        conditions.append("m.status=?")
        params.append(status)
    else:
        conditions.append("m.status!='archived'")
    if shift:
        conditions.append("m.shift=?")
        params.append(shift)
    if start:
        conditions.append("m.work_date>=?")
        params.append(str(start))
    if end:
        conditions.append("m.work_date<=?")
        params.append(str(end))
    if equipment:
        conditions.append("UPPER(m.equipment)=UPPER(?)")
        params.append(equipment)
    if lot:
        conditions.append("UPPER(m.lot)=UPPER(?)")
        params.append(lot)
    if q:
        pattern = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        conditions.append("LOWER(m.title||' '||m.body||' '||m.equipment||' '||m.lot) LIKE LOWER(?) ESCAPE '!'")
        params.append(pattern)
    limit = max(1, min(50, limit))
    with _store() as db:
        rows = db.execute(
            "SELECT m.*,COALESCE(r.seq,0) AS read_seq FROM agent.shift_messages m "
            "LEFT JOIN agent.shift_reads r ON r.id=m.id AND r.reader=? WHERE "
            + " AND ".join(conditions) +
            " ORDER BY CASE WHEN pinned=1 AND (expires='' OR expires>?) THEN 0 ELSE 1 END,"
            " updated DESC,m.id DESC LIMIT ? OFFSET ?", (*params, moment, limit+1, cursor)
        ).fetchall()
        unread = db.execute(
            "SELECT count(*) FROM agent.shift_messages m LEFT JOIN agent.shift_reads r ON r.id=m.id AND r.reader=? "
            "WHERE m.tenant=? AND m.department=? AND m.status!='archived' AND COALESCE(r.seq,0)<m.version",
            (user.user_id, user.tenant_id, area)
        ).fetchone()[0]
    result = []
    for row in rows[:limit]:
        item = _public(row, moment)
        item["unread"] = item.pop("read_seq") < item["version"]
        item["body"] = item["body"][:180]
        item["next_step"] = item["next_step"][:120]
        result.append(item)
    return {"department": area, "unread": unread, "items": result,
            "next_cursor": cursor+limit if len(rows)>limit else None}


def current_boundary():
    day, shift = shift_at(now())
    return shift_window(datetime.fromisoformat(day).date(), shift)[0] if shift != "unknown" else None


def highlights(user):
    area = scope(user, assistant=True)
    boundary = current_boundary()
    notices = list_messages(user, area, kind="notice", current_only=True, limit=10)
    active = list_messages(user, area, status="active", before=boundary, limit=10)
    return {"department": area, "known_shift": bool(boundary), "active": active, "notices": notices}


def detail(user, key, department=None, *, assistant=False, cursor=0, limit=30):
    area = scope(user, department, assistant=assistant)
    limit = max(1, min(50, limit))
    with _store() as db:
        item = _item(db, user, area, key)
        events = db.execute("SELECT seq,actor,created,action,body,image_id FROM agent.shift_events "
                            "WHERE id=? AND tenant=? AND seq>? AND seq<=? ORDER BY seq LIMIT ?",
                            (key, user.tenant_id, cursor, item["version"], limit+1)).fetchall()
    return {**_public(item, _timestamp(now())), "events": [dict(e) for e in events[:limit]],
            "next_cursor": events[limit-1]["seq"] if len(events)>limit else None}


def _mark(db, key, user, seq):
    db.execute("INSERT INTO agent.shift_reads(id,reader,seq) VALUES(?,?,?) "
               "ON CONFLICT(id,reader) DO UPDATE SET seq=excluded.seq WHERE shift_reads.seq<excluded.seq",
               (key, user.user_id, seq))


def mark_read(user, key, department, seq):
    area = scope(user, department)
    with _store(writing=True) as db:
        row = _item(db, user, area, key)
        if not 0 < seq <= row["version"]:
            _conflict()
        _mark(db, key, user, seq)
    return {"read": seq}


def _change(item, action, body, user, admin, moment):
    status = item["status"]
    owner = user.user_id == item["assignee"]
    if action in ("pin", "unpin", "archive") and not admin:
        _deny()
    if status == "archived":
        _conflict()
    if action in ("resolve", "release", "reopen") and not (owner or admin):
        _deny()
    if action in ("release", "resolve", "reopen", "reply", "correct", "archive") and not body:
        _bad()
    if action == "take":
        if status != "pending":
            _conflict()
        item.update(status="claimed", assignee=user.user_id)
    elif action in ("resolve", "release", "reopen"):
        if status != ("resolved" if action == "reopen" else "claimed"):
            _conflict()
        if action == "resolve":
            item["status"] = "resolved"
        else:
            item.update(status="pending", assignee="")
    elif action == "archive":
        if status in ("pending", "claimed"):
            _conflict()
        item.update(status="archived", pinned=0)
    elif action in ("pin", "unpin"):
        if action == "pin" and item["expires"] and item["expires"] <= moment:
            _conflict()
        item["pinned"] = int(action == "pin")
    elif action == "correct":
        if user.user_id != item["author"]:
            _deny()
        item["body"] = body
    elif action not in ("reply", "image"):
        _bad()


def publish(user, department, operation_id, *, action, key=None, version=None, body="", create=None, image=None):
    area = scope(user, department)
    admin = user.management.covers([area])
    instant = now()
    moment = _timestamp(instant)
    tenant, actor = user.tenant_id, user.user_id
    if re.search(r"(?:lca|tr|img|sess)_[0-9a-f]{16,}|/api/(?:sessions|chat/attachments)/",
                 body + " ".join(str(x) for x in (create or {}).values()), re.I):
        raise LoginProblem(422, "PRIVATE_REFERENCE", "请改为可共享的文字，不要粘贴私有会话或附件编号。")
    if action == "image":
        if not image:
            _bad()
        payload, mime = image
        data, _, _ = normalize_image(payload, mime)
    with _store(writing=True) as db:
        if getattr(db, "is_postgres", False):
            db.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (tenant + "/" + actor + "/" + operation_id,))
        seen = db.execute("SELECT id,action,seq,body,image_id FROM agent.shift_events WHERE tenant=? "
                          "AND actor=? AND operation_id=?", (tenant, actor, operation_id)).fetchone()
        if seen:
            old = _item(db, user, area, seen["id"])
            if (seen["action"] != action or seen["body"] != body or
                    (key and (seen["id"] != key or version != seen["seq"] - 1))
                    or (create and (any(create[k] != old[k] for k in ("title", "kind", "lot", "equipment", "next_step"))
                                    or (_timestamp(create["expires"]) if create["expires"] else "") != old["expires"]
                                    or (create["observed"] and _timestamp(create["observed"]) != old["observed"])))):
                _conflict()
            if action == "image":
                saved = db.execute("SELECT payload FROM agent.shift_images WHERE id=? AND image_id=?",
                                   (key, seen["image_id"])).fetchone()
                if not saved or bytes(saved["payload"]) != data:
                    _conflict()
            return {"id": seen["id"], "version": seen["seq"], "duplicate": True}
        if action == "create":
            kind = create["kind"]
            if kind == "notice" and not admin:
                _deny()
            observed = create["observed"]
            tracked = kind in ("handover", "incident")
            if tracked and (not observed or not create["next_step"]):
                _bad()
            observed = observed or instant
            expires = create["expires"]
            if expires and (kind != "notice" or _timestamp(expires) <= moment):
                _bad()
            observed_text = _timestamp(observed)
            if observed_text > moment:
                _bad()
            date, shift = shift_at(observed)
            key = "msg_" + uuid4().hex
            seq = 1
            db.execute("""INSERT INTO agent.shift_messages
                (id,tenant,department,kind,author,title,body,next_step,equipment,lot,observed,work_date,shift,
                 created,updated,status,version,expires) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, tenant, area, kind, actor, create["title"], body, create["next_step"],
                 create["equipment"], create["lot"], observed_text, date, shift, moment, moment,
                 "pending" if tracked else "open", seq, _timestamp(expires) if expires else ""))
        else:
            item = _item(db, user, area, key, lock=True)
            if version != item["version"]:
                _conflict()
            _change(item, action, body, user, admin, moment)
            seq = version + 1
            db.execute("UPDATE agent.shift_messages SET body=?,assignee=?,status=?,pinned=?,updated=?,version=? "
                       "WHERE id=? AND tenant=? AND department=? AND version=?",
                       (item["body"],item["assignee"],item["status"],item["pinned"],moment,seq,key,tenant,area,version))
        image_id = None
        if action == "image":
            image_id = "board_" + uuid4().hex
            db.execute("INSERT INTO agent.shift_images(image_id,id,mime,payload) VALUES(?,?,?,?)",
                       (image_id,key,mime,data))
        db.execute("INSERT INTO agent.shift_events(id,seq,tenant,actor,operation_id,action,body,created,image_id) "
                   "VALUES(?,?,?,?,?,?,?,?,?)", (key,seq,tenant,actor,operation_id,action,body,moment,image_id))
        _mark(db, key, user, seq)
    return {"id": key, "version": seq, "duplicate": False}


def read_image(user, key, department, image_id):
    area = scope(user, department)
    with _store() as db:
        _item(db, user, area, key)
        row = db.execute("SELECT mime,payload FROM agent.shift_images WHERE id=? AND image_id=?",
                         (key, image_id)).fetchone()
        if not row:
            _missing()
        return row["mime"], bytes(row["payload"])
