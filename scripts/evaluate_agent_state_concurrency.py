"""Offline workload for Agent session persistence on the native Windows pilot."""

from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
import json
from math import ceil
import os
from pathlib import Path
import sys
from threading import Barrier, Lock
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def percentiles(values):
    ordered = sorted(values)
    if not ordered:
        return {"p95": None, "p99": None}
    return {f"p{p}": round(ordered[ceil(len(ordered) * p / 100) - 1], 3) for p in (95, 99)}


async def fixture_agent(question, history, progress, **_):
    run_id = str(uuid4())
    await progress({"event": "run_started", "run_id": run_id})
    await progress({"event": "tool_started", "tool": "get_equipment_event_timeline", "arguments": {}})
    await asyncio.sleep(0.008)
    await progress({"event": "tool_finished", "tool": "get_equipment_event_timeline", "arguments": {},
                    "status": "ok", "rows": 1, "duration_ms": 8})
    answer = "合成值班记录。"
    await progress({"event": "answer_delta", "delta": answer})
    return {
        "answer": answer, "run_id": run_id, "model": "offline-fixture", "mode": "synthetic",
        "tool_trace": [{"tool": "get_equipment_event_timeline", "status": "ok", "rows": 1}],
        "sources": [{"reference_id": "FIXTURE-1", "source_type": "knowledge", "title": "Synthetic fixture"}],
    }


def checked(response, expected=200):
    if response.status_code != expected:
        raise RuntimeError(f"Unexpected HTTP status {response.status_code}: {response.json().get('error_code')}")
    return response.json()


def run_workload(backend, repeats, rounds):
    from tests.system.support import isolated_system_environment

    isolated_system_environment()
    from fastapi.testclient import TestClient
    import app.main as main
    from app.bootstrap.storage_identity_assembly import configured_result_store
    from app.core.settings import get_settings
    from app.core.storage_identity_ports import install_storage_identity, storage_identity_bindings
    from app.persistence import postgres_agent_state

    dsn = os.getenv("FAB_AGENT_STATE_POSTGRESQL_DSN", "").strip()
    if bool(dsn) != (backend == "postgres"):
        raise ValueError("Backend selection must match the configured PostgreSQL DSN")
    if dsn:
        postgres_agent_state.initialize(dsn)
    bindings = storage_identity_bindings()
    durations, lock_wait = [], []
    guard = Lock()

    class MeasuredConnection:
        def __init__(self, connection):
            self._connection = connection

        def __getattr__(self, name):
            return getattr(self._connection, name)

        def execute(self, sql, params=()):
            if sql.startswith("BEGIN IMMEDIATE") or "FOR UPDATE" in sql:
                started = perf_counter()
                try:
                    return self._connection.execute(sql, params)
                finally:
                    with guard:
                        lock_wait.append((perf_counter() - started) * 1000)
            return self._connection.execute(sql, params)

    def measure(factory):
        @contextmanager
        def measured():
            started = perf_counter()
            try:
                with factory() as connection:
                    yield MeasuredConnection(connection)
            finally:
                with guard:
                    durations.append((perf_counter() - started) * 1000)
        return measured

    measurements = []
    install_storage_identity(replace(bindings, agent_session_factory=measure(bindings.agent_session)))
    try:
        with (
            patch.object(main, "run_agent", side_effect=fixture_agent),
            TestClient(main.app) as client,
        ):
            token = uuid4().hex[:10]
            factory = configured_result_store()
            tenant = get_settings().enterprise_default_tenant_id
            for scenario in ("independent", "shared", "retry", "mixed"):
                for concurrency in (1, 5, 10, 20):
                    identities = [
                        {"X-User-ID": f"pg-bench-{token}-{i}" if scenario != "shared" else f"pg-bench-{token}-shared"}
                        for i in range(concurrency)
                    ]
                    sessions = []
                    for i, headers in enumerate(identities):
                        if i and scenario == "shared":
                            sessions.append(sessions[0])
                        else:
                            sessions.append(checked(client.post("/api/sessions", headers=headers))["session_id"])
                    verified = {
                        **identities[0],
                        "X-User-ID": f"pg-bench-{token}-other",
                    }
                    checked(client.get(f"/api/sessions/{sessions[0]}", headers=verified), 404)
                    size = concurrency * repeats * rounds
                    expected_messages = repeats * rounds
                    request_id = lambda index: f"pg-bench-{token}-{scenario}-{index:06d}"
                    if scenario == "retry":
                        for i, headers in enumerate(identities):
                            checked(client.post("/api/chat", headers=headers, json={
                                "session_id": sessions[i], "message": "重复提交夹具", "client_message_id": request_id(i),
                            }))
                    retries = 0
                    statuses, latency = [], []
                    durations.clear()
                    lock_wait.clear()
                    wait0 = postgres_agent_state._pool(dsn).get_stats() if dsn else {}
                    start = perf_counter()
                    with ThreadPoolExecutor(max_workers=concurrency) as executor:
                        for replicate in range(repeats * rounds):
                            gate = Barrier(concurrency)

                            def send(i):
                                index = i if scenario == "retry" else replicate * concurrency + i
                                request = {
                                    "session_id": sessions[i], "message": "重复提交夹具" if scenario == "retry" else "值班并发夹具",
                                    "client_message_id": request_id(index),
                                }
                                gate.wait()
                                began = perf_counter()
                                try:
                                    if scenario == "mixed":
                                        factory.save(tenant_id=tenant, owner_id=identities[i]["X-User-ID"],
                                                     session_id=sessions[i], run_id="mixed-fixture", call_id=request_id(index),
                                                     metadata={"tool":"get_equipment_event_timeline"}, content=[{"value": index}],
                                                     permit=lambda: True)
                                    response = client.post("/api/chat", json=request, headers=identities[i])
                                    data = response.json()
                                    return response.status_code, (perf_counter() - began) * 1000, bool(data.get("cached"))
                                except Exception as exc:
                                    return type(exc).__name__, (perf_counter() - began) * 1000, False

                            for code, elapsed, cached in executor.map(send, range(concurrency)):
                                statuses.append(code)
                                latency.append(elapsed)
                                retries += int(cached)
                    elapsed_s = perf_counter() - start
                    snapshot_durations, snapshot_locks = durations[:], lock_wait[:]
                    wait1 = postgres_agent_state._pool(dsn).get_stats() if dsn else {}
                    if all(code == 200 for code in statuses):
                        for index, session_id in enumerate(dict.fromkeys(sessions)):
                            details = checked(client.get(f"/api/sessions/{session_id}", headers=identities[index]))
                            original = 1 if scenario == "retry" else expected_messages * (concurrency if scenario == "shared" else 1)
                            assert len(details["messages"]) == original * 2, (scenario, concurrency, len(details["messages"]))
                        if scenario == "retry":
                            assert retries == size
                    failures = {str(code): statuses.count(code) for code in set(statuses) if code != 200}
                    measurements.append({
                        "scenario": scenario, "concurrency": concurrency, "requests": size,
                        "successes": statuses.count(200), "failures": failures, "cached": retries,
                        "success_per_second": round(statuses.count(200) / elapsed_s, 3),
                        "http_ms": percentiles(latency), "persistence_context_ms": percentiles(snapshot_durations),
                        "write_lock_ms": percentiles(snapshot_locks),
                        "postgres_pool": {
                            key: wait1.get(key, 0) - wait0.get(key, 0)
                            for key in ("requests_queued", "requests_wait_ms", "requests_errors")
                        } if dsn else None,
                    })
                    print(f"{backend} {scenario} n={concurrency}: {statuses.count(200)}/{size}", file=sys.stderr, flush=True)
                    for index, session_id in enumerate(dict.fromkeys(sessions)):
                        checked(client.delete(f"/api/sessions/{session_id}/permanent", headers=identities[index]))
    finally:
        install_storage_identity(bindings)
    return {"backend": backend, "python": sys.version.split()[0], "platform": sys.platform,
            "repeats": repeats, "rounds_per_repeat": rounds, "results": measurements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=["sqlite", "postgres"])
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 10 or not 1 <= args.rounds <= 10:
        parser.error("repeats and rounds must be within 1–10")
    result = run_workload(args.backend, args.repeats, args.rounds)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return int(any(row["failures"] for row in result["results"]))


if __name__ == "__main__":
    raise SystemExit(main())
