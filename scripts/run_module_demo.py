"""Run a MOD-026 fixture in the installed Profile's isolated interpreter."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
import sysconfig
import time
from datetime import date
from pathlib import Path


def case(name, inputs, action):
    started = time.perf_counter()
    try:
        result = action()
    except Exception as error:  # noqa: BLE001 - Report the failing fixture without exception data.
        outcome = {"status": "FAIL", "error_type": type(error).__name__}
    else:
        outcome = {"status": "PASS", "result": result}
    return {
        "id": name,
        "input": inputs,
        **outcome,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def tool_sources():
    from app.bootstrap import enterprise_tools_demo, named_queries_demo

    def lot(mode, arguments, role="analyst", budget=1):
        args = [
            "--tool",
            "get_lot_identity",
            "--mode",
            mode,
            "--role",
            role,
            "--max-tool-calls",
            str(budget),
            "--arguments",
            json.dumps(arguments),
        ]
        output = asyncio.run(
            named_queries_demo._run(named_queries_demo._parser().parse_args(args))
        )
        (result,) = output["typed_results"]
        return {
            "binding": {
                "tool": result["tool"],
                "version": result["version"],
                "source": output["adapter_kind"],
            },
            "result": result["data"],
            "tool_status": result["status"],
            "error": result["error"],
            "sources": list(output["sources"].values()),
            "model_calls": output["model_response_calls"],
            "admitted_calls": output["guard"]["total_calls"],
            "events": output["events"],
        }

    def read(mode):
        result = lot(mode, {"lot_id": "LOT-001"})
        (row,) = result["result"]
        assert (row["lot_id"], row["wafer_count"], row["good_wafers"]) == (
            "LOT-001",
            25,
            24,
        )
        assert result["binding"]["tool"] == "get_lot_identity"
        assert result["tool_status"] == "succeeded" and result["admitted_calls"] == 1
        assert result["model_calls"] == (0 if mode == "ready" else 2)
        (source,) = result["sources"]
        assert source["source_kind"] == "fake" and source["scope"]["lot_ids"] == [
            "LOT-001"
        ]
        (finished,) = (
            event
            for event in result["events"]
            if event["event"] == "tool_call_finished"
        )
        assert finished["run_id"] and finished["tool_call_id"] and finished["rows"] == 1
        return result

    def rejected(arguments, role, expected, budget=1):
        result = lot("ready", arguments, role, budget)
        assert result["error"]["code"] == expected
        assert (
            result["admitted_calls"] == 0
            and result["result"] is None
            and not result["sources"]
        )
        return result

    def provider():
        args = enterprise_tools_demo._parser().parse_args(
            [
                "--adapter",
                "provider",
                "--tool",
                "query_enterprise_data",
                "--arguments",
                '{"entity":"lots","limit":1}',
            ]
        )
        output = asyncio.run(enterprise_tools_demo._run(args))
        (result,) = output["typed_results"]
        assert result["status"] == "succeeded"
        data = result["data"]
        (row,) = data["records"]
        assert data["entity"] == "lots" and row["lot_id"] == "DEMO-L000000000001"
        assert data["page"]["count"] == data["page"]["limit"] == 1
        assert data["page"]["next_cursor"] and output["sources"]
        return {
            "binding": output["adapter_kind"],
            "data": result["data"],
            "sources": output["sources"],
        }

    lot_args = {"lot_id": "LOT-001"}
    invalid_args = {**lot_args, "sql": "unexpected"}
    return [
        case("lot-ready", {"mode": "ready", **lot_args}, lambda: read("ready")),
        case("lot-loop", {"mode": "loop", **lot_args}, lambda: read("loop")),
        case(
            "extra-parameter",
            invalid_args,
            lambda: rejected(invalid_args, "analyst", "INVALID_ARGUMENTS"),
        ),
        case(
            "viewer-denied",
            {"role": "viewer", **lot_args},
            lambda: rejected(lot_args, "viewer", "ROLE_DENIED"),
        ),
        case(
            "budget-exhausted",
            {**lot_args, "max_tool_calls": 0},
            lambda: rejected(lot_args, "analyst", "BUDGET_EXHAUSTED", budget=0),
        ),
        case("provider-dto-page", {"entity": "lots", "limit": 1}, provider),
    ]


def skill_release():
    from app.bootstrap.litho_cpk_demo import run_litho_cpk_demo_sync
    from app.intent_runtime.routing import route_question

    question = "分析 LITHO 在 2026-10-01 到 2026-10-08 的 Cpk 和制程异常"
    as_of = date(2026, 10, 31)

    def cpk(mode, role):
        result = run_litho_cpk_demo_sync(mode, role=role)
        plan = result["plan"]
        trace = result["trace"]
        assert len(trace) == 5
        assert result["metadata"]["skill_id"] == "litho-cpk-diagnostic"
        sufficient = result["evidence"].evidence_sufficient
        coverage = result["validation"].coverage
        measurement = None
        if role == "viewer":
            assert {item["status"] for item in trace} == {"blocked"}
            assert not any(result["source_calls"].values()) and not sufficient
            assert coverage["required_covered"] == 0
        else:
            assert {item["status"] for item in trace} == {"ok"}
            assert sum(result["source_calls"].values()) == 5 and sufficient
            assert coverage["required_covered"] == coverage["required_total"] == 3
            (observation,) = (
                item
                for item in result["observations"]
                if item.tool == "get_process_capability"
            )
            (row,) = observation.result
            measurement = {
                key: row[key]
                for key in ("equipment_id", "samples", "cpk", "metric_unit")
            }
            assert measurement == {
                "equipment_id": "LITHO-01",
                "samples": 40,
                "cpk": 1.0,
                "metric_unit": "nm",
            }
        return {
            "binding": result["metadata"],
            "plan": {
                "id": plan.plan_id,
                "steps": [
                    {
                        "id": step.step_id,
                        "tool": step.tool,
                        "depends_on": list(step.depends_on),
                    }
                    for step in plan.steps
                ],
            },
            "tools": [
                {
                    "id": item["tool"],
                    "status": item["status"],
                    "rows": item.get("rows"),
                    "sources": item.get("sources", []),
                }
                for item in trace
            ],
            "source_calls": result["source_calls"],
            "model_calls": result["model_calls"],
            "measurement": measurement,
            "evidence_sufficient": sufficient,
            "coverage": coverage,
        }

    def route():
        result = route_question(question, as_of)
        assert (
            result.intent == "capability_excursion"
            and result.request_type == "diagnosis"
        )
        return {
            "intent": result.intent,
            "request_type": result.request_type,
            "business_topics": result.business_topics,
        }

    return [
        case("route", {"question": question, "as_of": as_of.isoformat()}, route),
        case(
            "cpk-ready",
            {"question": question, "mode": "ready", "role": "analyst"},
            lambda: cpk("ready", "analyst"),
        ),
        case(
            "cpk-loop",
            {"question": question, "mode": "loop", "role": "analyst"},
            lambda: cpk("loop", "analyst"),
        ),
        case(
            "cpk-denied",
            {"question": question, "mode": "ready", "role": "viewer"},
            lambda: cpk("ready", "viewer"),
        ),
    ]


def memory_context():
    from app.memory_system.context.history import build_contextualizer_messages

    history = [
        {"role": "user", "content": "上一轮：查看设备报警", "message_id": 1},
        {"role": "tool", "content": "不进入上下文的工具正文", "message_id": 2},
        {"role": "assistant", "content": "CMP-02 报警 3 次", "message_id": 3},
    ]
    question = "它是哪台设备？"

    def window(budget):
        messages = build_contextualizer_messages(
            question, history, character_budget=budget
        )
        retained = messages[1:-1]
        assert messages[-1] == {"role": "user", "content": question}
        assert sum(len(item["content"]) for item in retained) <= budget
        assert all(item["role"] != "tool" for item in retained)
        return {"history": retained, "question": messages[-1]["content"]}

    def empty():
        result = window(1)
        assert result["history"] == []
        return result

    def bounded():
        result = window(40)
        assert result["history"][0]["content"] == "[message_id=3] CMP-02 报警 3 次"
        return result

    return [
        case(
            "bounded-history",
            {"history": history, "question": question, "character_budget": 40},
            bounded,
        ),
        case(
            "exhausted-history-budget",
            {"history": history, "question": question, "character_budget": 1},
            empty,
        ),
    ]


def application_storage():
    from app.persistence.tool_result_store import ResultStoreError, ToolResultStore

    path = Path.cwd() / "demo-results.db"
    scope = {"tenant_id": "demo", "owner_id": "engineer", "session_id": "demo-session"}
    content = [{"value": 7}, {"value": 11}]
    store = ToolResultStore(path)
    store.initialize()

    def save():
        return store.save(
            **scope,
            run_id="demo-run",
            call_id="demo-tool",
            metadata={"queried_at": "2026-11-15"},
            content=content,
            permit=lambda: True,
        )

    reference = save()

    def read():
        reopened = ToolResultStore(path)
        first = reopened.read(
            **scope, result_ref=reference, limit=1, permit=lambda: True
        )
        second = reopened.read(
            **scope,
            result_ref=reference,
            limit=1,
            cursor=first["next_cursor"],
            permit=lambda: True,
        )
        assert first["units"] + second["units"] == content
        assert second["next_cursor"] is None
        return {
            "pages": [first["units"], second["units"]],
            "queried_at": first["queried_at"],
        }

    def denied(subject):
        try:
            store.read(**subject, result_ref=reference, permit=lambda: True)
        except ResultStoreError as error:
            assert error.code == "RESULT_UNAVAILABLE"
            return {"error_code": error.code}
        raise AssertionError("unavailable snapshot became readable")

    def revoke():
        store.revoke_session(**scope)
        return denied(scope)

    other = {**scope, "owner_id": "other-engineer"}
    return [
        case(
            "persist-and-page", {"scope": scope, "rows": content, "page_size": 1}, read
        ),
        case("cross-owner-read", other, lambda: denied(other)),
        case("revoke-session", scope, revoke),
    ]


def model_transport():
    import httpx

    from app.model_gateway.streaming import stream_completion

    url = "https://provider.invalid/v1/chat/completions"
    tool_delta = {
        "index": 0,
        "id": "c1",
        "type": "function",
        "function": {"name": "lookup", "arguments": '{"lot":"A1"}'},
    }
    delta = {
        "id": "demo-response",
        "choices": [{"delta": {"content": "fixture", "tool_calls": [tool_delta]}}],
    }
    events = [json.dumps(delta), json.dumps({"usage": {"total_tokens": 7}})]

    async def notify(*_):
        return None

    async def stream(done):
        lines = [*events, "[DONE]"] if done else events[:1]
        body = "".join(f"data: {line}\n\n" for line in lines).encode()

        def handler(request):
            assert request.url == httpx.URL(url)
            return httpx.Response(200, content=body)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as client:
            return await stream_completion(
                client,
                url,
                {},
                {"model": "offline", "messages": []},
                None,
                notify=notify,
                disclosure_checker=lambda _: True,
            )

    def complete():
        assistant, usage, response_id = asyncio.run(stream(True))
        (tool,) = assistant["tool_calls"]
        assert tool["function"] == tool_delta["function"]
        assert (assistant["content"], usage, response_id) == (
            "fixture",
            {"total_tokens": 7},
            "demo-response",
        )
        return {
            "text": assistant["content"],
            "tool": tool["function"],
            "usage": usage,
            "response_id": response_id,
        }

    def interrupted():
        try:
            asyncio.run(stream(False))
        except ValueError as error:
            assert "[DONE]" in str(error)
            return {"error": str(error)}
        raise AssertionError("incomplete stream was accepted")

    return [
        case(
            "sse-complete",
            {"transport": "MockTransport", "events": [*events, "[DONE]"]},
            complete,
        ),
        case(
            "sse-interrupted",
            {"transport": "MockTransport", "events": events[:1]},
            interrupted,
        ),
    ]


DEMOS = {
    "tool_sources": tool_sources,
    "skill_release": skill_release,
    "model_transport": model_transport,
    "application_storage": application_storage,
    "memory_context": memory_context,
}


def run(profile, manifest_path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    members = set(manifest["profiles"][profile]["source_files"])
    purelib = Path(sysconfig.get_path("purelib")).resolve()
    demo_db = Path.cwd() / "demo-results.db"
    asyncio_lib = (Path(sys.base_prefix) / "Lib" / "asyncio").resolve()
    blocked = []

    def audit(event, args):
        if (
            event == "sqlite3.connect"
            and profile == "application_storage"
            and Path(args[0]).resolve() == demo_db
        ):
            return
        # asyncio's Windows wakeup socket uses a local TCP pair.
        if (
            event == "socket.connect"
            and os.name == "nt"
            and isinstance(args[1], tuple)
            and args[1][0] == "127.0.0.1"
            and any(
                frame.function == "_make_self_pipe"
                and Path(frame.filename).resolve().is_relative_to(asyncio_lib)
                for frame in inspect.stack()
            )
        ):
            return
        if event in {
            "socket.connect",
            "socket.getaddrinfo",
            "socket.gethostbyname",
            "sqlite3.connect",
            "subprocess.Popen",
            "os.system",
        }:
            blocked.append(event)
            raise RuntimeError("unexpected demo side effect")

    sys.addaudithook(audit)
    cases = DEMOS[profile]()
    assert not blocked
    imports = []
    for name, module in tuple(sys.modules.items()):
        if name == "app" or name.startswith("app."):
            origin = Path(module.__file__).resolve().relative_to(purelib).as_posix()
            assert origin in members, origin
            imports.append(origin)
    assert imports
    return {"cases": cases, "installed_imports": sorted(imports), "network_calls": 0}


if __name__ == "__main__":
    print(
        json.dumps(
            run(sys.argv[1], Path(sys.argv[2])), ensure_ascii=False, allow_nan=False
        )
    )
