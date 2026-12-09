"""Review and publish declarative Skill files in the instance, alongside its capability directory."""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from contextlib import closing
from uuid import uuid4

from ..core.employee_directory import OPEN_DEPARTMENTS, LoginProblem
from ..skills.resources import read_resource_text
from . import capability_catalog as catalog


def _database():
    path = catalog.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS skill_import_drafts (id TEXT PRIMARY KEY, tenant TEXT, actor TEXT,"
        " name TEXT, version TEXT, files TEXT, previous TEXT, expires REAL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS skill_import_versions (name TEXT, version TEXT, release TEXT,"
        " PRIMARY KEY(name,version))"
    )
    return db


def stage(package, principal, manager):
    name = package.document.name
    data = catalog.skill_details(package)
    rules = catalog.policies()
    entries = catalog.inventory(rules)
    with closing(_database()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        previous = catalog.registration_in(db, "skill", name)
        if manager and previous:
            manager.require(previous["access"])
        now = time.time()
        db.execute("DELETE FROM skill_import_drafts WHERE expires<=?", (now,))
        who = (principal.tenant_id, principal.user_id)
        pending = db.execute(
            "SELECT count(*) FROM skill_import_drafts WHERE tenant=? AND actor=?", who
        ).fetchone()[0]
        if pending >= 12:
            raise LoginProblem(
                409,
                "SKILL_DRAFT_LIMIT",
                "待发布草稿已满，请先关闭已有草稿，或待其到期后再试。",
            )
        draft = uuid4().hex
        db.execute(
            "INSERT INTO skill_import_drafts VALUES (?,?,?,?,?,?,?,?)",
            (
                draft,
                *who,
                name,
                data["version"],
                json.dumps(package.files, ensure_ascii=False),
                json.dumps(previous, sort_keys=True),
                now + 3600,
            ),
        )
    return {
        **data,
        "draft_id": draft,
        "files": sorted(package.files),
        "missing": catalog.missing_dependencies(data, entries, rules),
        "department_missing": {
            dept: catalog.missing_dependencies(data, entries, rules, [dept])
            for dept in sorted(OPEN_DEPARTMENTS)
            if manager is None or manager.scope.covers([dept])
        },
        "access": previous["access"] if previous else None,
        "groups": previous["groups"] if previous else [],
        "previously_registered": previous is not None,
    }


def _draft(db, key, principal):
    row = db.execute(
        "SELECT * FROM skill_import_drafts WHERE id=? AND tenant=? AND actor=? AND expires>?",
        (key, principal.tenant_id, principal.user_id, time.time()),
    ).fetchone()
    if row is None:
        raise LoginProblem(
            404,
            "SKILL_DRAFT_NOT_FOUND",
            "草稿已过期、已关闭或不可访问，请重新选择文件。",
        )
    return row


def discard(key, principal):
    with closing(_database()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _draft(db, key, principal)
        db.execute(
            "DELETE FROM skill_import_drafts WHERE id=? AND tenant=? AND actor=?",
            (key, principal.tenant_id, principal.user_id),
        )


def _same_files(root, files):
    existing = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    return existing == files.keys() and all(
        read_resource_text(root, path) == text for path, text in files.items()
    )


def publish(key, principal, registration, manager):
    created = None
    try:
        with closing(_database()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            draft = _draft(db, key, principal)
            name, version = draft["name"], draft["version"]
            previous = catalog.registration_in(db, "skill", name)
            if manager:
                if previous:
                    manager.require(previous["access"])
                manager.validate_new(registration["access"])
            if previous != json.loads(draft["previous"]):
                raise LoginProblem(
                    409,
                    "SKILL_DRAFT_STALE",
                    "已发布技能或开放范围已有更新，请重新预览。",
                )
            files = json.loads(draft["files"])
            release = None
            storage = catalog.db_path().parent / "skill-packages"
            if version:
                historical = db.execute(
                    "SELECT release FROM skill_import_versions WHERE name=? AND version=?",
                    (name, version),
                ).fetchone()
                bundled = catalog.skills_root() / name
                if historical:
                    release = historical[0]
                    check = storage / release / name
                elif (bundled / "manifest.json").is_file() and catalog.inspect_skill(
                    bundled
                ).manifest.version == version:
                    check = bundled
                else:
                    check = None
                if check is not None and not _same_files(check, files):
                    raise LoginProblem(
                        409,
                        "SKILL_VERSION_CONFLICT",
                        "该技能版本已有不同内容，请为变更使用新的版本号。",
                    )
            if release is None:
                release = uuid4().hex
                destination = storage / release
                destination.mkdir(parents=True, exist_ok=False)
                created = destination
                root = destination / name
                for relative, content in files.items():
                    path = root / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content.encode("utf-8"))
                if version:
                    db.execute(
                        "INSERT INTO skill_import_versions VALUES (?,?,?)",
                        (name, version, release),
                    )
            catalog.write_registration(
                db, "skill", name, registration, manager, release=release
            )
            db.execute("DELETE FROM skill_import_drafts WHERE id=?", (key,))
        return {"registered": True, "name": name, "version": version}
    except BaseException:
        if created:
            shutil.rmtree(created)
        raise
