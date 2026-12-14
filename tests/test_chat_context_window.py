import asyncio
import unittest

from app.model_gateway.context_window import ContextWindowExceeded, capture_context_usage, fit_context
from app.model_gateway.gateway import HttpModelSession, ModelEndpoint


def profile(limit):
    return {"model_id": "custom-model", "revision": "test", "model_tokens": 131072,
            "deployment_tokens": limit, "effective_tokens": limit}


def message(role, content):
    return {"role": role, "content": content}


class ModelContextWindowTests(unittest.IsolatedAsyncioTestCase):
    async def test_fitted_wire_request_and_last_input_are_scoped_to_each_chat(self):
        payload = {"messages": [message("system", "保留规则"), message("user", "早" * 900),
                                message("assistant", "旧答"), message("user", "当班问题")],
                   "tools": [{"type": "function", "function": {"name": "read_event"}}]}

        async def call(limit, count):
            captured = []
            async def send(client, url, headers, wire, progress, stream_state):
                captured.append(wire)
                await asyncio.sleep(0)
                return {}, {"prompt_tokens": count, "completion_tokens": 91, "total_tokens": 9000}, None

            endpoint = ModelEndpoint("openai-compatible", "org/custom:Q4", "http://localhost/v1", "",
                                     context_profile=profile(limit))
            with capture_context_usage() as sample:
                await HttpModelSession(None, endpoint, send).stream(payload, None)
                self.assertEqual(sample["input_tokens"], count)
                self.assertEqual(sample["source"], "reported")
                return captured[0], sample

        (small, small_usage), (large, large_usage) = await asyncio.gather(call(512, 81), call(80000, 976))
        self.assertEqual(small["messages"], [payload["messages"][0], payload["messages"][-1]])
        self.assertEqual(small["tools"], payload["tools"])
        self.assertEqual(large["messages"], payload["messages"])
        self.assertEqual((small_usage["trimmed_messages"], large_usage["trimmed_messages"]), (2, 0))

    async def test_tool_followup_replaces_first_request_usage(self):
        replies = iter([{"prompt_tokens": 700, "completion_tokens": 30,
                         "completion_tokens_details": {"reasoning_tokens": 10}},
                        {"prompt_tokens": 500, "completion_tokens": 18}])

        async def send(*args):
            return {}, next(replies), None

        endpoint = ModelEndpoint("openai-compatible", "custom", "local", "", context_profile=profile(None))
        session = HttpModelSession(None, endpoint, send)
        messages = [message("developer", "Rules"), message("user", "Query")]
        tools = [{"type": "function", "function": {"name": "read_event"}}]
        with capture_context_usage() as sample:
            await session.stream({"messages": messages, "tools": tools}, None)
            self.assertEqual(sample["reasoning_tokens"], 10)
            messages.extend([{"role": "assistant", "tool_calls": [{"id": "c1"}]},
                             {"role": "tool", "tool_call_id": "c1", "content": "Private result"}])
            await session.stream({"messages": messages, "tools": tools}, None)
            self.assertEqual((sample["input_tokens"], sample["output_tokens"]), (500, 18))
            self.assertIsNone(sample["reasoning_tokens"])
            self.assertIsNone(sample["effective_tokens"])
            self.assertEqual({k: v["count"] for k, v in sample["input_breakdown"].items()},
                             {"system": 1, "definitions": 1, "content": 2, "tool": 1})
            self.assertNotIn("Private result", str(sample))

    async def test_absent_service_count_is_estimated_without_inventing_a_window(self):
        async def send(*args):
            return {}, {}, None
        endpoint = ModelEndpoint("openai-compatible", "custom", "local", "", context_profile=profile(None))
        with capture_context_usage() as sample:
            self.assertFalse(sample)
            await HttpModelSession(None, endpoint, send).stream({"messages": [message("user", "问题")]}, None)
            self.assertEqual(sample["source"], "estimated")
            self.assertGreater(sample["input_tokens"], 0)
            self.assertIsNone(sample["effective_tokens"])

    def test_fixed_instructions_schemas_and_current_tool_chain_are_never_discarded(self):
        payload = {"messages": [message("system", "规则"), message("user", "当前问题"),
                                {"role": "assistant", "tool_calls": [{"id": "call-1"}]},
                                {"role": "tool", "tool_call_id": "call-1", "content": "证据" * 1500}],
                   "tools": [{"name": "read"}]}
        with self.assertRaises(ContextWindowExceeded):
            fit_context(payload, profile(512))
        self.assertEqual(len(payload["messages"]), 4)
        with self.assertRaises(ContextWindowExceeded):
            fit_context({"messages": [message("user", "短")], "tools": ["定义" * 1000]}, profile(128))

    def test_output_reservation_and_nontext_unknown(self):
        value = {"messages": [message("user", "短")], "max_completion_tokens": 8000}
        actual, estimate, _ = fit_context(value, profile(128))
        self.assertLessEqual(actual["max_completion_tokens"] + estimate, 128)
        self.assertNotIn("max_tokens", actual)
        actual, _, _ = fit_context({**value, "max_completion_tokens": 5000}, profile(8192))
        self.assertEqual(actual["max_completion_tokens"], 5000)
        actual, _, _ = fit_context({**value, "max_completion_tokens": 0}, profile(8192))
        self.assertEqual(actual["max_completion_tokens"], 0)
        _, estimate, _ = fit_context({"messages": [message("user", [{"type": "image_url"}])]}, profile(None))
        self.assertIsNone(estimate)

    async def test_refusal_never_opens_a_provider_request_or_invents_a_sample(self):
        async def unexpected_send(*args):
            self.fail("provider contacted after the deployment-window preflight refused the request")

        endpoint = ModelEndpoint("openai-compatible", "local", "local", "", context_profile=profile(128))
        with capture_context_usage() as sample:
            with self.assertRaises(ContextWindowExceeded):
                await HttpModelSession(None, endpoint, unexpected_send).stream(
                    {"messages": [message("user", "当班问题" * 1000)]}, None
                )
            self.assertEqual(sample["source"], "not_sent")
            self.assertIsNone(sample["input_tokens"])
