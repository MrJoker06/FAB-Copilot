"""Explicit maintenance commands for the optional PostgreSQL Agent state store."""

from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.persistence import postgres_agent_state as store


def _columns(cursor):
    return tuple(item[0] for item in cursor.description)


def _lock_postgres(connection):
    tables = ", ".join(table for table, _ in store.TABLES)
    connection.execute("SET LOCAL search_path TO agent, pg_catalog")
    connection.execute(f"LOCK TABLE {tables} IN SHARE ROW EXCLUSIVE MODE")


def import_state(dsn, sqlite_snapshot):
    """Merge a consistent SQLite snapshot. A conflicting existing row rolls back the import."""
    uri = Path(sqlite_snapshot).resolve(strict=True).as_uri() + "?mode=ro"
    stats = {}
    with closing(sqlite3.connect(uri, uri=True)) as source, store._driver().connect(dsn) as target:
        source.execute("BEGIN")
        _lock_postgres(target)
        for table, keys in store.TABLES:
            cursor = source.execute(f"SELECT * FROM {table}")
            columns = _columns(cursor)
            names = ", ".join(f'"{name}"' for name in columns)
            values = ", ".join("%s" for _ in columns)
            where = " AND ".join(f"{key}=%s" for key in keys)
            inserted = retained = 0
            for row in cursor:
                result = target.execute(
                    f"INSERT INTO {table} ({names}) VALUES ({values}) ON CONFLICT DO NOTHING RETURNING 1",
                    row,
                ).fetchone()
                if result is not None:
                    inserted += 1
                    continue
                prior = target.execute(
                    f"SELECT {names} FROM {table} WHERE {where}",
                    tuple(row[columns.index(key)] for key in keys),
                ).fetchone()
                if prior != row:
                    raise ValueError(f"existing PostgreSQL data differs in {table}")
                retained += 1
            stats[table] = {"inserted": inserted, "retained": retained}
        for table, column in store.IDENTITIES:
            seq = target.execute("SELECT pg_get_serial_sequence(%s, %s)", (table, column)).fetchone()[0]
            maximum = target.execute(f"SELECT MAX({column}) FROM {table}").fetchone()[0]
            if maximum is not None:
                last = target.execute("SELECT pg_sequence_last_value(%s::regclass)", (seq,)).fetchone()[0]
                target.execute("SELECT setval(%s::regclass, %s, true)", (seq, max(last or 0, maximum)))
    return stats


def export_state(dsn, sqlite_template, destination):
    """Back up the SQLite layout, then replace only Agent state in a new copy."""
    path = Path(destination)
    if path.exists():
        raise FileExistsError("export destination must be a new path")
    uri = Path(sqlite_template).resolve(strict=True).as_uri() + "?mode=ro"
    path.touch(exist_ok=False)
    try:
        return _export_to_new_file(dsn, uri, path)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _export_to_new_file(dsn, uri, path):
    with (
        closing(sqlite3.connect(uri, uri=True)) as template,
        closing(sqlite3.connect(path)) as target,
        store._driver().connect(dsn) as source,
    ):
        template.backup(target)
        _lock_postgres(source)
        target.execute("PRAGMA foreign_keys=ON")
        target.execute("BEGIN IMMEDIATE")
        for table, _ in reversed(store.TABLES):
            target.execute(f"DELETE FROM {table}")
        stats = {}
        for table, _ in store.TABLES:
            cursor = source.execute(f"SELECT * FROM {table}")
            columns = _columns(cursor)
            stats[table] = target.executemany(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                cursor,
            ).rowcount
        if target.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("export failed foreign key checks")
        target.commit()
        return stats


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("initialize")
    inbound = actions.add_parser("import-sqlite")
    inbound.add_argument("--snapshot", type=Path, required=True)
    outbound = actions.add_parser("export-sqlite")
    outbound.add_argument("--template", type=Path, required=True)
    outbound.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args(argv)
    dsn = os.getenv("FAB_AGENT_STATE_POSTGRESQL_DSN", "").strip()
    if not dsn:
        parser.error("Set FAB_AGENT_STATE_POSTGRESQL_DSN to a dedicated PostgreSQL database")
    if args.action == "initialize":
        store.initialize(dsn)
        result = {"schema_version": store.SCHEMA_VERSION}
    elif args.action == "import-sqlite":
        result = import_state(dsn, args.snapshot)
    else:
        result = export_state(dsn, args.template, args.destination)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
