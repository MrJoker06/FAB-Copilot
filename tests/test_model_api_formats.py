import json
import unittest
from functools import partial
from unittest.mock import patch

import httpx

from app.model_gateway.api_formats import CHAT, MESSAGES, OLLAMA, RESPONSES, FormatError, endpoint_url, prepare_request
from app.model_gateway.compatibility import ModelCompatibilityError, _stream_probe
from app.model_gateway.compatibility import check_model_transport, provider_request_options
from app.model_gateway.context_window import capture_context_usage
from app.model_gateway.gateway import HttpModelSession, ModelEndpoint
from app.model_gateway.streaming import stream_completion


TOOL = {"type": "function", "function": {"name": "read_lot", "description": "Read lot",
        "parameters": {"type": "object", "properties": {"lot": {"type": "string"}}, "required": ["lot"]}}}
CALL = {"id": "c1", "type": "function", "function": {"name": "read_lot", "arguments": '{"lot":"L8"}'}}
QUESTION = {"role": "user", "content": "查批次"}
PATH = {CHAT: "/edge/v1/chat/completions", RESPONSES: "/edge/v1/responses", MESSAGES: "/edge/v1/messages", OLLAMA: "/edge/api/chat"}


def frames(fmt, *, tool=False):
    if fmt == RESPONSES:
        item = {"type": "function_call", "id": "fc1", "call_id": "c1", **CALL["function"]}
        events = [
            {"type": "response.output_item.added", "output_index": 0, "item": {**item, "arguments": ""}},
            {"type": "response.function_call_arguments.delta", "output_index": 0, "item_id": "fc1", "delta": '{"lot":'},
            {"type": "response.function_call_arguments.delta", "output_index": 0, "item_id": "fc1", "delta": '"L8"}'},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
        ] if tool else [{"type": "response.output_text.delta", "delta": "结果"}]
        return events + [{"type": "response.completed", "response": {"id": "r1", "status": "completed",
                         "output": [item] if tool else [], "usage": {"input_tokens": 28, "output_tokens": 5}}}]
    if fmt == MESSAGES:
        block = {"type": "tool_use", "id": "c1", "name": "read_lot", "input": {}} if tool else {"type": "text", "text": ""}
        delta = {"type": "input_json_delta", "partial_json": CALL["function"]["arguments"]} if tool else {"type": "text_delta", "text": "结果"}
        return [{"type": "message_start", "message": {"id": "m1", "usage": {"input_tokens": 21, "cache_read_input_tokens": 7}}},
                {"type": "content_block_start", "index": 0, "content_block": block},
                {"type": "content_block_delta", "index": 0, "delta": delta}, {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": "tool_use" if tool else "end_turn"}, "usage": {"output_tokens": 5}},
                {"type": "message_stop"}]
    if fmt == OLLAMA:
        msg = {"tool_calls": [{"function": {"name": "read_lot", "arguments": {"lot": "L8"}}}]} if tool else {"content": "结果"}
        return [{"message": msg, "done": False}, {"message": {"content": ""}, "done": True, "prompt_eval_count": 28, "eval_count": 5}]
    delta = {"tool_calls": [{"index": 0, **CALL}]} if tool else {"content": "结果"}
    return [{"id": "chat1", "choices": [{"delta": delta}]}, {"choices": [], "usage": {"prompt_tokens": 28, "completion_tokens": 5}}, "[DONE]"]


def response(fmt, events):
    def line(evt):
        value = evt if isinstance(evt, str) else json.dumps(evt, ensure_ascii=False)
        return value + "\n" if fmt == OLLAMA else "data: " + value + "\n\n"
    kind = "application/x-ndjson" if fmt == OLLAMA else "text/event-stream"
    return httpx.Response(200, headers={"content-type": kind}, content="".join(map(line, events)).encode())


def private_frames(fmt, *, complete=True):
    events = frames(fmt, tool=True)
    if fmt == RESPONSES:
        reasoning = {"type": "reasoning", "id": "rs1", "summary": []}
        if complete:
            reasoning["encrypted_content"] = "fixture-opaque"
        events[-1]["response"]["output"].insert(1, reasoning)
    else:
        block = {"type": "thinking", "thinking": "fixture-private"}
        if complete:
            block["signature"] = "fixture-signature"
        events[1:1] = [{"type": "content_block_start", "index": 1, "content_block": block},
                       {"type": "content_block_stop", "index": 1}]
    return events


class ModelApiFormatTests(unittest.IsolatedAsyncioTestCase):
    async def test_signed_provider_continuation_only_replayed_inside_same_session(self):
        for fmt in (RESPONSES, MESSAGES):
            with self.subTest(fmt=fmt):
                sent, visible = [], []
                def wire(req):
                    sent.append(json.loads(req.content))
                    return response(fmt, private_frames(fmt) if len(sent) == 1 else frames(fmt))
                async def notify(callback, event):
                    visible.append(event)
                send = partial(stream_completion, notify=notify, disclosure_checker=lambda _: True)
                payload = {"model":"plant", "messages":[QUESTION], "tools":[TOOL], "reasoning_effort":"high"}
                endpoint = ModelEndpoint("openai-compatible", "plant", "http://loopback", "local", api_format=fmt)
                async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
                    session = HttpModelSession(client, endpoint, send)
                    assistant, usage, _ = await session.stream(payload, None)
                    self.assertNotIn("fixture-", json.dumps([assistant, usage, visible]))
                    payload["messages"] += [assistant, {"role":"tool", "tool_call_id":"c1", "content":"8 rows"}]
                    await session.stream(payload, None)
                    await HttpModelSession(client, endpoint, send).stream(payload, None)
                    self.assertNotIn("fixture-", json.dumps(sent[2]))
                if fmt == RESPONSES:
                    self.assertEqual(sent[0]["include"], ["reasoning.encrypted_content"])
                    self.assertEqual(sent[1]["input"][-2]["encrypted_content"], "fixture-opaque")
                else:
                    blocks = sent[1]["messages"][-2]["content"]
                    self.assertIn({"type":"thinking", "thinking":"fixture-private", "signature":"fixture-signature"}, blocks)
                for complete in (False, True):
                    # A caller without a model session cannot safely replay opaque state.
                    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response(fmt, private_frames(fmt, complete=complete)))) as client:
                        with self.assertRaises(FormatError) as error:
                            await send(client, endpoint.request_url, {}, {**payload, "messages":[QUESTION]}, None, api_format=fmt)
                        self.assertEqual(error.exception.category, "thinking_tool_roundtrip")

    async def test_native_admin_probe_uses_same_endpoint_and_validates_proposed_tool(self):
        for fmt in (RESPONSES, MESSAGES, OLLAMA):
            with self.subTest(fmt=fmt):
                seen = []
                def wire(req):
                    self.assertEqual(req.url.path, PATH[fmt])
                    body = json.loads(req.content)
                    seen.append(body)
                    if not body.get("tools"):
                        return response(fmt, frames(fmt))
                    events = frames(fmt, tool=True)
                    if fmt == RESPONSES:
                        item = {"type":"function_call", "call_id":"c1", "id":"fc1", "name":"compatibility_probe", "arguments":'{"ok":true}'}
                        events = [{"type":"response.completed","response":{"status":"completed","output":[item]}}]
                    elif fmt == MESSAGES:
                        events[1]["content_block"]["name"] = "compatibility_probe"
                        events[2]["delta"]["partial_json"] = '{"ok":true}'
                    else:
                        events[0]["message"]["tool_calls"][0]["function"] = {"name":"compatibility_probe", "arguments":{"ok":True}}
                        self.assertNotIn("Authorization", req.headers)
                    return response(fmt, events)
                endpoint = ModelEndpoint("openai-compatible", "plant", "http://loopback/edge/v1", "" if fmt == OLLAMA else "local", api_format=fmt)
                async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
                    result = await check_model_transport(endpoint, {"streaming":True,"tool_calls":True}, client=client)
                self.assertEqual(result["scope"], "model_transport")
                self.assertEqual([c["name"] for c in result["checks"]], ["connectivity_streaming","tool_calls","context_load","limits"])
                self.assertEqual(len(seen), 3)

    def test_native_reasoning_uses_protocol_not_model_name_and_credentials_are_scoped(self):
        from app.core.model_capabilities import normalize_capability_declaration, thinking_settings
        from app.core.model_credentials import resolve_model_api_key

        declaration = {"thinking":True, "reasoning_dialect":"qwen"}
        native = normalize_capability_declaration({"thinking":True, "api_format":RESPONSES}, provider_model="qwen/site")
        self.assertEqual(native["thinking_effort"], "high")
        self.assertNotIn("reasoning_dialect", native)
        restored = normalize_capability_declaration({**declaration, "api_format":RESPONSES}, provider_model="qwen/site")
        self.assertEqual(restored["reasoning_dialect"], "qwen")
        self.assertEqual(provider_request_options("openai-compatible", True, "medium", dialect="deepseek"),
                         {"thinking":{"type":"enabled"}, "reasoning_effort":"medium"})
        self.assertEqual(provider_request_options("openai-compatible", False, dialect="deepseek"), {"thinking":{"type":"disabled"}})
        for fmt in (CHAT, RESPONSES, MESSAGES, OLLAMA):
            settings = thinking_settings({**declaration, "api_format":fmt}, provider_model="qwen/site")
            opts = provider_request_options("openai-compatible", True, "high", "qwen/site", settings["dialect"])
            body = prepare_request({"model":"qwen/site", "messages":[QUESTION], **opts}, fmt)
            if fmt == CHAT:
                self.assertEqual(body["chat_template_kwargs"]["reasoning_effort"], "xhigh")
            elif fmt == RESPONSES:
                self.assertEqual(body["reasoning"], {"effort":"high"})
            elif fmt == MESSAGES:
                self.assertEqual(body["output_config"], {"effort":"high"})
            else:
                self.assertIs(body["think"], True)
        with patch("app.core.model_credentials.get_stored_model_api_key", return_value=None), patch.dict(
                "os.environ", {"DEEPSEEK_API_KEY":"isolated-service-key"}, clear=True):
            self.assertEqual(resolve_model_api_key("plant", "openai-compatible", model_specific=True), "")
            with patch.dict("os.environ", {"FAB_MODEL_API_KEY__PLANT":"dedicated-test-key"}):
                self.assertEqual(resolve_model_api_key("plant", "openai-compatible", model_specific=True), "dedicated-test-key")

    def test_engineer_scope_and_service_default_are_independent(self):
        from app.core.model_capabilities import normalize_capability_declaration, thinking_settings
        from app.model_gateway.compatibility import preview_reasoning_parameters

        caps = dict(api_format=OLLAMA, thinking=True, thinking_controls={"values":["low","medium","high"],"default":"medium"},
                    thinking_effort_options=["low","high"], thinking_effort="high")
        saved = normalize_capability_declaration(caps)
        self.assertEqual(saved["thinking_controls"]["default"], "medium")
        settings = thinking_settings({**saved, "api_format": OLLAMA})
        self.assertEqual((settings["options"], settings["effort"]), (["low","high"], "high"))
        for patch_values in ({"thinking_effort":"medium"}, {"thinking_effort_options":["ultra"]},
                             {"thinking_controls":{"values":[True,"low"],"default":"low"}},
                             {"thinking_controls":{"values":["low","low"],"default":"low"}},
                             {"thinking_controls":{"values":["low"],"default":"absent"}}):
            with self.subTest(patch_values=patch_values), self.assertRaises(ValueError):
                normalize_capability_declaration({**caps, **patch_values})
        for dialect, selected, expected in (
            ("ollama_levels","high",{"think":"high"}), ("ollama_toggle","off",{"think":False}),
            ("ollama_default","off",{}), ("qwen_toggle","off",{"chat_template_kwargs":{"enable_thinking":False}}),
            ("qwen","medium",{"chat_template_kwargs":{"enable_thinking":True,"reasoning_effort":"medium"}}),
        ):
            fmt = OLLAMA if dialect.startswith("ollama") else CHAT
            self.assertEqual(preview_reasoning_parameters(fmt,"openai-compatible","local",dialect,True,selected),expected)

    async def test_each_format_executes_text_stream_and_correlated_tool_roundtrip(self):
        for fmt in (CHAT, RESPONSES, MESSAGES, OLLAMA):
            with self.subTest(fmt=fmt):
                seen, progress = [], []
                async def wire(req):
                    self.assertEqual(req.url.path, PATH[fmt])
                    self.assertNotIn("local-only", str(req.url))
                    self.assertEqual("authorization" in req.headers, fmt != MESSAGES)
                    if fmt == MESSAGES:
                        self.assertEqual(req.headers["anthropic-version"], "2023-06-01")
                        self.assertEqual(req.headers["x-api-key"], "local-only")
                    data = json.loads(req.content)
                    seen.append(data)
                    return response(fmt, frames(fmt, tool=len(seen) == 1))
                async def notify(callback, event):
                    progress.append(event.get("delta"))
                profile = {"model_id": "plant", "revision": fmt, "effective_tokens": 6000}
                base = "http://loopback/edge" if fmt == OLLAMA else "http://loopback/edge/v1"
                ep = ModelEndpoint("openai-compatible", "plant", base, "local-only", context_profile=profile, api_format=fmt)
                protocol = partial(stream_completion, notify=notify, disclosure_checker=lambda _: True)
                async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
                    session = HttpModelSession(client, ep, protocol)
                    payload = {"model": "plant", "messages": [{"role": "system", "content": "policy"}, QUESTION],
                               "max_tokens": 129, "tools": [TOOL], "tool_choice": "auto"}
                    with capture_context_usage() as sample:
                        assistant, _, _ = await session.stream(payload, None)
                        call, = assistant["tool_calls"]
                        self.assertEqual(json.loads(call["function"]["arguments"]), {"lot": "L8"})
                        payload["messages"] += [assistant, {"role": "tool", "tool_call_id": call["id"], "content": "8 rows"}]
                        final, usage, _ = await session.stream(payload, None)
                        self.assertEqual(final["content"], "结果")
                        self.assertEqual((sample["source"], sample["input_tokens"], usage["completion_tokens"]), ("reported", 28, 5))
                self.assertEqual("".join(progress), "结果")
                self.assertEqual(len(seen), 2)
                req = seen[1]
                if fmt == RESPONSES:
                    self.assertFalse(req["store"])
                    self.assertNotIn("messages", req)
                    self.assertEqual(req["input"][-1], {"type": "function_call_output", "call_id": "c1", "output": "8 rows"})
                    self.assertEqual(req["tools"][0]["name"], "read_lot")
                    self.assertEqual(req["max_output_tokens"], 129)
                elif fmt == MESSAGES:
                    self.assertEqual(req["system"], "policy")
                    self.assertEqual(req["messages"][-1]["content"][0]["tool_use_id"], "c1")
                    self.assertEqual(req["tools"][0]["input_schema"], TOOL["function"]["parameters"])
                elif fmt == OLLAMA:
                    self.assertEqual(req["options"]["num_predict"], 129)
                    self.assertEqual(req["messages"][-1]["tool_name"], "read_lot")
                    self.assertIsInstance(req["messages"][-2]["tool_calls"][0]["function"]["arguments"], dict)
                    self.assertNotIn("stream_options", req)
                else:
                    self.assertEqual(req["messages"][-1]["tool_call_id"], "c1")
                    self.assertEqual(req["stream_options"], {"include_usage": True})

    async def test_native_probe_requires_terminal_event_and_rejects_truncated_streams(self):
        for fmt in (RESPONSES, MESSAGES, OLLAMA):
            for valid in (True, False):
                with self.subTest(fmt=fmt, valid=valid):
                    events = frames(fmt)
                    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response(fmt, events if valid else events[:-1]))) as client:
                        args = (client, "http://loopback/test", {}, {"model": "plant", "messages": [QUESTION]}, fmt)
                        if valid:
                            self.assertEqual((await _stream_probe(*args))["content"], "结果")
                        else:
                            with self.assertRaises(ModelCompatibilityError) as caught:
                                await _stream_probe(*args)
                            self.assertEqual(caught.exception.category, "incomplete_sse")

    def test_tool_scope_and_parameters_are_not_silently_relaxed(self):
        from app.model_gateway.api_formats import validate_reply
        msg = {"model": "plant", "messages": [QUESTION], "tools": [TOOL], "tool_choice": "none"}
        self.assertNotIn("tools", prepare_request(msg, OLLAMA))
        with self.assertRaises(FormatError):
            validate_reply(msg, {"tool_calls": [CALL]})
        for data in ({"tool_choice": {"type": "function", "function": {"name": "other"}}}, {"tools": []}, {}):
            payload = {**msg, "tool_choice": "auto", **data}
            if not data:
                bad = {**CALL, "function": {"name": "read_lot", "arguments": "[]"}}
            else:
                bad = CALL
            with self.assertRaises(FormatError):
                validate_reply(payload, {"tool_calls": [bad]})
        for fmt in (RESPONSES, MESSAGES, OLLAMA):
            with self.assertRaises(FormatError):
                prepare_request({**msg, "messages": [{"role":"tool", "tool_call_id":"orphan", "content":"x"}]}, fmt)
            self.assertEqual(endpoint_url("http://plant" + PATH[fmt], fmt), "http://plant" + PATH[fmt])

    def test_messages_enforces_generic_json_and_constrained_thinking_tools(self):
        from app.model_gateway.api_formats import validate_reply
        payload = {"model": "plant", "messages": [QUESTION], "response_format": {"type":"json_object"}}
        self.assertIn("JSON object", prepare_request(payload, MESSAGES)["system"])
        validate_reply(payload, {"content": '{"ok":true}'})
        for malformed in ("[]", "not JSON", ""):
            with self.assertRaises(FormatError) as failure:
                validate_reply(payload, {"content":malformed})
            self.assertEqual(failure.exception.category, "structured_context")
        schema = {"type":"object","properties":{"ok":{"type":"boolean"}},"additionalProperties":False}
        wire = prepare_request({**payload, "response_format":{"type":"json_schema","json_schema":{"name":"context","schema":schema}}}, MESSAGES)
        self.assertEqual(wire["output_config"]["format"]["schema"], schema)
        payload = {"model":"plant","messages":[QUESTION],"reasoning_effort":"high","tools":[TOOL],
                   "tool_choice":{"type":"function","function":{"name":"read_lot"}}}
        self.assertEqual(prepare_request(payload, MESSAGES)["tool_choice"], {"type":"auto"})
        with self.assertRaises(FormatError):
            validate_reply(payload, {"content":"missing tool"})
