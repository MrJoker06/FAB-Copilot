"""Disposable FTS catalogue. No FAB imports, shared files or network dependencies."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path


def build_database(path: Path, documents):
    if path.exists():
        raise FileExistsError("liteRAG requires an empty temporary directory")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE VIRTUAL TABLE records USING fts5(
            tenant UNINDEXED, area UNINDEXED, reference UNINDEXED, state UNINDEXED,
            step UNINDEXED, title, body, version UNINDEXED, tokenize='trigram')""")
        db.executemany("INSERT INTO records VALUES(?,?,?,?,?,?,?,?)", documents)


def _public(row):
    ref = row["reference"]
    item = dict(reference_id=ref, title=row["title"], excerpt=row["body"], version=row["version"])
    if ref.startswith("KB-"):
        return dict(item, source_type="knowledge", status="Active", chunk_id=int(ref[3:]),
                    source=f"SOP-{ref}", page_number=2, section="复核字段",
                    process_steps=row["step"], authority=5, content=row["body"],
                    equipment_families="ALL", effective_date="2026-01-01", owner="合成资料组")
    return dict(item, source_type="case", case_status="Validated", case_id=ref,
                source="历史案例库", process_step=row["step"], summary=row["body"],
                problem="交接记录漏项", solution="核对原始量测记录", result=row["body"])


def visible(path, identity, kinds, *, query=None, limit=50, reference=None, process=None):
    tenant, department = identity
    args = [tenant, department]
    criteria = ["tenant=?", "area IN ('*', ?)"]
    kinds_sql = []
    if "knowledge" in kinds:
        kinds_sql.append("(substr(reference,1,3)='KB-' AND state='Active')")
    if "case" in kinds:
        kinds_sql.append("(substr(reference,1,5)='CASE-' AND state='Validated')")
    criteria.append("(" + " OR ".join(kinds_sql) + ")")
    if reference:
        criteria.append("reference=?")
        args.append(reference)
    if process:
        criteria.append("step IN ('ALL', ?)")
        args.append(process)
    # Do not accept MATCH expressions from clients. Rank only published rows within the ACL.
    matches = []
    if query is not None:
        terms = re.findall(r"[a-zA-Z0-9_-]+|[\u4e00-\u9fff]+", query)
        for word in terms:
            if len(word) < 3:
                continue
            if len(word) > 4 and not word.isascii():
                matches.extend(word[i:i + 3] for i in range(len(word) - 2))
            else:
                matches.append(word)
        if matches:
            criteria.append("records MATCH ?")
            args.append(" OR ".join(f'"{s}"' for s in list(dict.fromkeys(matches))[:32]))
        elif terms:
            criteria.append("instr(title || body, ?) > 0")
            args.append(terms[0])
        else:
            return []
    order = "rank, reference" if matches else "reference"
    statement = "SELECT * FROM records WHERE " + " AND ".join(criteria) + f" ORDER BY {order} LIMIT ?"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [_public(row) for row in db.execute(statement, [*args, limit])]
