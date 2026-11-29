"""Offline contracts and opt-in real PostgreSQL cutover checks."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from app.persistence import postgres_agent_state as pg
from app.persistence.department_schemas import AGENT_SCHEMA
from scripts.migrate_agent_state_postgres import export_state, import_state


class AgentStateSchemaTests(TestCase):
    def test_shared_state_tables_have_matching_primary_keys_and_no_model_registry(self):
        ddl = pg.schema_sql()
        for table, _keys in pg.TABLES:
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table} (", ddl)
        self.assertNotIn("model_catalog", ddl)
        self.assertNotIn("AUTOINCREMENT", ddl)
        self.assertNotIn("json_valid", ddl)
        self.assertIn("WHERE role='user' AND client_message_id IS NOT NULL", ddl)
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.executescript(AGENT_SCHEMA)
            for table, keys in pg.TABLES:
                primary = sorted((row[5], row[1]) for row in connection.execute(f"PRAGMA table_info({table})") if row[5])
                self.assertEqual(tuple(name for _, name in primary), keys)

    def test_postgres_rows_preserve_both_read_forms(self):
        row = pg.StateRow(("session_id", "message_id"), ("id-001", 24))
        self.assertEqual((row["message_id"], row[0]), (24, "id-001"))
        self.assertEqual(dict(row), {"session_id": "id-001", "message_id": 24})


class PostgreSQLCutoverTests(TestCase):
    def test_real_import_retry_conflict_and_rollback_keep_state(self):
        dsn = os.getenv("FAB_POSTGRES_PILOT_TEST_DSN")
        if not dsn:
            self.skipTest("requires a disposable PostgreSQL pilot database")
        pg.initialize(dsn)
        with TemporaryDirectory() as raw:
            snapshot = Path(raw) / "source.db"
            rollback = Path(raw) / "rollback.db"
            key = "pg-cutover-fixture"
            with closing(sqlite3.connect(snapshot)) as source, source:
                source.executescript(AGENT_SCHEMA)
                source.execute(
                    "INSERT INTO chat_sessions(session_id,title,created_at,updated_at) VALUES (?,?,?,?)",
                    (key, "交接记录", "2026-08-07", "2026-08-07"),
                )
                source.execute(
                    """INSERT INTO chat_messages(message_id,session_id,role,content,created_at,client_message_id)
                       VALUES (100001,?,'user','first','2026-08-07','fixture-source')""",
                    (key,),
                )
            try:
                first = import_state(dsn, snapshot)
                self.assertEqual(first["chat_messages"], {"inserted": 1, "retained": 0})
                self.assertEqual(import_state(dsn, snapshot)["chat_messages"], {"inserted": 0, "retained": 1})

                with closing(sqlite3.connect(snapshot)) as source, source:
                    source.execute("UPDATE chat_messages SET content='conflicting' WHERE message_id=100001")
                    source.execute("INSERT INTO chat_sessions(session_id,title,created_at,updated_at) VALUES ('reject-me','new','2026-08-07','2026-08-07')")
                with self.assertRaisesRegex(ValueError, "chat_messages"):
                    import_state(dsn, snapshot)

                with pg.session(dsn) as connection:
                    self.assertIsNone(connection.execute("SELECT 1 FROM chat_sessions WHERE session_id='reject-me'").fetchone())

                with closing(sqlite3.connect(snapshot)) as source, source:
                    source.execute("DELETE FROM chat_sessions WHERE session_id='reject-me'")
                    source.execute("UPDATE chat_messages SET content='first' WHERE message_id=100001")
                self.assertEqual(import_state(dsn, snapshot)["chat_messages"], {"inserted": 0, "retained": 1})

                with pg.session(dsn) as connection:
                    message = connection.execute(
                        """INSERT INTO chat_messages(session_id,role,content,created_at)
                           VALUES (?,'assistant','trial write','2026-08-08') RETURNING message_id""",
                        (key,),
                    ).fetchone()[0]
                    self.assertGreater(message, 100001)
                    connection.execute(
                        """INSERT INTO agent_runs(run_id,session_id,user_message_id,assistant_message_id,
                           model,mode,status,started_at,completed_at) VALUES ('fixture-run',?,100001,?,'offline','fixture',
                           'success','2026-08-08','2026-08-08')""",
                        (key, message),
                    )

                self.assertEqual(export_state(dsn, snapshot, rollback)["chat_messages"], 2)
                with closing(sqlite3.connect(rollback)) as exported:
                    self.assertEqual(exported.execute(
                        "SELECT content FROM chat_messages ORDER BY message_id"
                    ).fetchall(), [("first",), ("trial write",)])
                    self.assertEqual(exported.execute(
                        "SELECT user_message_id,assistant_message_id FROM agent_runs"
                    ).fetchone(), (100001, message))
            finally:
                with pg.session(dsn) as connection:
                    connection.execute("DELETE FROM chat_sessions WHERE session_id=?", (key,))

    def test_real_http_rejects_concurrent_replay_until_the_first_turn_is_saved(self):
        dsn = os.getenv("FAB_POSTGRES_PILOT_TEST_DSN")
        if not dsn:
            self.skipTest("requires a disposable PostgreSQL pilot database")
        from concurrent.futures import ThreadPoolExecutor
        import asyncio
        from threading import Event
        from unittest.mock import patch
        from uuid import uuid4
        from tests.system.support import isolated_system_environment

        isolated_system_environment()
        from fastapi.testclient import TestClient
        import app.main as main

        pg.initialize(dsn)
        entered = Event()
        unblock = Event()

        async def fixture(_question, _history, progress, **_):
            started = str(uuid4())
            await progress({"event": "run_started", "run_id": started})
            entered.set()
            if not await asyncio.to_thread(unblock.wait, 15):
                raise TimeoutError("fixture inactivity")
            return {"answer": "one saved answer", "run_id": started, "model": "offline", "tool_trace": []}

        with (
            patch.dict(os.environ, {"FAB_AGENT_STATE_POSTGRESQL_DSN": dsn}),
            patch.object(main, "run_agent", side_effect=fixture),
            TestClient(main.app) as client,
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            session = client.post("/api/sessions").json()["session_id"]
            request = {"message": "重复请求测试", "session_id": session, "client_message_id": "same-key-01"}
            first = executor.submit(client.post, "/api/chat/stream", json=request)
            try:
                self.assertTrue(entered.wait(8))
                waiting = client.post("/api/chat", json=request)
                self.assertEqual(waiting.status_code, 409, waiting.text)
                self.assertTrue(waiting.json()["retryable"])
            finally:
                unblock.set()
            self.assertEqual(first.result(timeout=15).status_code, 200)
            replay = client.post("/api/chat", json=request)
            self.assertTrue(replay.json()["cached"], replay.text)
            self.assertEqual(len(client.get(f"/api/sessions/{session}").json()["messages"]), 2)
            self.assertEqual(client.delete(f"/api/sessions/{session}/permanent").status_code, 200)
