"""Read provider events into the chat-delta contract shared by runtime and probes."""
import json
from uuid import uuid4

from .api_formats import CHAT, MESSAGES, OLLAMA, RESPONSES, FormatError, object_arguments


def _chunk(delta=None, *, usage=None, finish=None, response_id=None):
    result = {"choices": [{"delta": delta or {}, "finish_reason": finish}]}
    if usage:
        result["usage"] = usage
    if response_id:
        result["id"] = response_id
    return result


def _usage(value, *, cached=False, ollama=False):
    if not isinstance(value, dict):
        return {}
    inp = value.get("prompt_eval_count" if ollama else "input_tokens")
    out = value.get("eval_count" if ollama else "output_tokens")
    result = {}
    if type(inp) is int and inp >= 0:
        if cached:
            inp += sum(n for n in (value.get("cache_creation_input_tokens"), value.get("cache_read_input_tokens")) if type(n) is int and n >= 0)
        result["prompt_tokens"] = inp
    if type(out) is int and out >= 0:
        result["completion_tokens"] = out
    if len(result) == 2:
        result["total_tokens"] = inp + out
    details = value.get("output_tokens_details")
    if isinstance(details, dict):
        reasoning = details.get("reasoning_tokens")
        if type(reasoning) is int and reasoning >= 0:
            result["completion_tokens_details"] = {"reasoning_tokens": reasoning}
    return result


def _call(index, ref, name, args):
    if type(index) is not int or index < 0 or not isinstance(ref, str) or not ref or not isinstance(name, str) or not name:
        raise FormatError("模型返回的工具调用编号或名称无效。", "tool_call")
    values = object_arguments(args)
    return _chunk({"tool_calls": [{"index": index, "id": ref, "type": "function",
                                  "function": {"name": name, "arguments": json.dumps(values, ensure_ascii=False)}}]})


class _Responses:
    def __init__(self):
        self.calls = {}
        self.opaque_reasoning = False
        self.items = {}
        self.continuation = None
        self.text_seen = False

    def feed(self, event):
        kind = event.get("type")
        if kind in {"error", "response.failed", "response.incomplete"}:
            raise FormatError("Responses API 返回失败或不完整结果。")
        if kind in {"response.output_text.delta", "response.refusal.delta"}:
            self.text_seen = True
            yield _chunk({"content": event["delta"]})
        if kind in {"response.output_item.added", "response.output_item.done"}:
            item, index = event["item"], event["output_index"]
            if kind == "response.output_item.done":
                self.items[index] = item
            if item.get("type") == "reasoning":
                self.opaque_reasoning = True
            if item.get("type") == "function_call":
                if index in self.calls and self.calls[index]["call_id"] != item["call_id"]:
                    raise FormatError("Responses 工具调用编号前后不一致。", "tool_call")
                current = self.calls.setdefault(index, {**item, "arguments": ""})
                if item.get("arguments"):
                    current["arguments"] = item["arguments"]
        elif kind == "response.function_call_arguments.delta":
            item = self.calls.get(event["output_index"])
            if not item or (event.get("item_id") and item.get("id") != event["item_id"]):
                raise FormatError("Responses 工具参数没有对应的调用。", "tool_call")
            item["arguments"] += event["delta"]
        elif kind == "response.completed":
            resp = event["response"]
            if resp.get("status", "completed") != "completed":
                raise FormatError("Responses API 未完成。")
            for index, item in enumerate(resp.get("output", [])):
                self.items[index] = item
                if item.get("type") == "reasoning":
                    self.opaque_reasoning = True
                if item.get("type") == "function_call":
                    former = self.calls.get(index)
                    if former and former["call_id"] != item["call_id"]:
                        raise FormatError("Responses 结束帧的调用编号不匹配。", "tool_call")
                    self.calls[index] = item
                if item.get("type") == "message" and not self.text_seen:
                    for part in item.get("content", []):
                        if part.get("type") in {"output_text", "refusal"}:
                            yield _chunk({"content": part.get("text") or part.get("refusal") or ""})
            if self.opaque_reasoning and self.calls:
                items = [item for _, item in sorted(self.items.items())]
                reasoning = [item for item in items if item.get("type") == "reasoning"]
                if not reasoning or any(not item.get("encrypted_content") for item in reasoning):
                    raise FormatError("Responses 未提供工具续接所需的 encrypted_content。", "thinking_tool_roundtrip")
                if any(item.get("type") not in {"reasoning", "message", "function_call"} for item in items):
                    raise FormatError("Responses 工具续接包含未支持的原生项。", "thinking_tool_roundtrip")
                refs = tuple(item["call_id"] for _, item in sorted(self.calls.items()))
                if tuple(item["call_id"] for item in items if item["type"] == "function_call") != refs:
                    raise FormatError("Responses 工具续接缺少完整的调用项。", "thinking_tool_roundtrip")
                self.continuation = (refs, items)
            for index, item in sorted(self.calls.items()):
                yield _call(index, item["call_id"], item["name"], item["arguments"])
            yield _chunk(usage=_usage(resp.get("usage")), response_id=resp.get("id"), finish="tool_calls" if self.calls else "stop")
            yield None


class _Messages:
    def __init__(self):
        self.usage = {}
        self.id = None
        self.blocks = {}
        self.tools = {}
        self.finished = {}
        self.continuation = None
        self.thinking = False
        self.finish = None

    def feed(self, event):
        kind = event.get("type")
        if kind == "error":
            raise FormatError("Messages API 返回流式错误。")
        if kind == "message_start":
            self.id = event["message"].get("id")
            self.usage.update(event["message"].get("usage") or {})
        elif kind == "content_block_start":
            index, block = event["index"], event["content_block"]
            if index in self.blocks or index in self.finished:
                raise FormatError("Messages 内容块编号重复。")
            self.blocks[index] = {**block, "arguments_delta": ""}
            if block.get("type") in {"thinking", "redacted_thinking"}:
                self.thinking = True
            if block.get("type") == "text" and block.get("text"):
                yield _chunk({"content": block["text"]})
        elif kind == "content_block_delta":
            block = self.blocks.get(event["index"])
            if block is None:
                raise FormatError("Messages 缺少内容块起始事件。")
            delta = event["delta"]
            if delta.get("type") == "text_delta" and block["type"] == "text":
                block["text"] = block.get("text", "") + delta["text"]
                yield _chunk({"content": delta["text"]})
            if delta.get("type") == "thinking_delta" and block["type"] == "thinking":
                block["thinking"] = block.get("thinking", "") + delta["thinking"]
            if delta.get("type") == "signature_delta" and block["type"] == "thinking":
                block["signature"] = block.get("signature", "") + delta["signature"]
            if delta.get("type") == "input_json_delta" and block["type"] == "tool_use":
                block["arguments_delta"] += delta["partial_json"]
        elif kind == "content_block_stop":
            index = event["index"]
            block = self.blocks.pop(index, None)
            if block is None:
                raise FormatError("Messages 内容块缺少开始事件。")
            if block["type"] == "tool_use":
                self.tools[index] = block
            self.finished[index] = block
        elif kind == "message_delta":
            self.usage.update(event.get("usage") or {})
            self.finish = event.get("delta", {}).get("stop_reason")
        elif kind == "message_stop":
            if self.blocks or not self.id or not self.finish:
                raise FormatError("Messages 消息缺少完整结束事件。", "incomplete_sse")
            if self.tools and self.finish != "tool_use":
                raise FormatError("Messages 工具调用被中断或结束原因不匹配。", "tool_call")
            if self.thinking and self.tools:
                native = []
                for _, block in sorted(self.finished.items()):
                    if (block["type"] == "thinking" and not block.get("signature")) or (block["type"] == "redacted_thinking" and not block.get("data")):
                        raise FormatError("Messages 缺少工具续接所需的签名或原生块。", "thinking_tool_roundtrip")
                    rebuilt = {k: v for k, v in block.items() if k != "arguments_delta"}
                    if block["type"] == "tool_use":
                        rebuilt["input"] = object_arguments(block["arguments_delta"] or block.get("input"))
                    native.append(rebuilt)
                self.continuation = (tuple(b["id"] for _, b in sorted(self.tools.items())), native)
            for index, block in sorted(self.tools.items()):
                yield _call(index, block["id"], block["name"], block["arguments_delta"] or block.get("input"))
            finish = {"tool_use": "tool_calls", "max_tokens": "length"}.get(self.finish, "stop")
            yield _chunk(usage=_usage(self.usage, cached=True), response_id=self.id, finish=finish)
            yield None


class _Ollama:
    def __init__(self):
        self.count = 0

    def feed(self, event):
        if event.get("error"):
            raise FormatError("Ollama 返回流式错误。")
        message = event.get("message") or {}
        if message.get("thinking"):
            yield _chunk({"reasoning_content": message["thinking"]})
        if message.get("content"):
            yield _chunk({"content": message["content"]})
        for call in message.get("tool_calls") or []:
            fn = call["function"]
            ref = call.get("id") or "ollama_" + uuid4().hex
            yield _call(self.count, ref, fn["name"], fn["arguments"])
            self.count += 1
        if event.get("done") is True:
            if self.count and event.get("done_reason") == "length":
                raise FormatError("Ollama 的工具调用超过生成上限。", "tool_call")
            reason = "tool_calls" if self.count else event.get("done_reason", "stop")
            yield _chunk(usage=_usage(event, ollama=True), finish=reason)
            yield None


async def stream_chunks(response, fmt, *, max_lines=None, max_bytes=None, continuations=None):
    decoder = {RESPONSES: _Responses, MESSAGES: _Messages, OLLAMA: _Ollama}.get(fmt)
    decoder = decoder() if decoder else None
    size = count = 0
    async for line in response.aiter_lines():
        if max_lines is not None:
            count += 1
            size += len(line.encode("utf-8", "replace"))
            if count > max_lines or size > max_bytes:
                raise FormatError("模型流式响应超过探针上限。", "response_limit")
        line = line.strip()
        if fmt != OLLAMA:
            if not line.startswith("data:"):
                continue
            line = line[5:].strip()
            if line == "[DONE]":
                if fmt == CHAT:
                    yield None
                    return
                continue
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            raise FormatError("模型返回了不合法的流式 JSON。", "malformed_sse") from None
        if not isinstance(event, dict):
            raise FormatError("模型流式 JSON 根对象无效。")
        if fmt == CHAT:
            if event.get("error"):
                raise FormatError("Chat Completions 返回流式错误。")
            yield event
        else:
            try:
                for normalized in decoder.feed(event):
                    if normalized is None and getattr(decoder, "continuation", None):
                        if continuations is None:
                            raise FormatError("此工具轮需要同一模型请求会话续接。", "thinking_tool_roundtrip")
                        key, blocks = decoder.continuation
                        continuations[key] = blocks
                    yield normalized
                    if normalized is None:
                        return
            except (KeyError, TypeError, AttributeError):
                raise FormatError("模型流式事件缺少必要字段。") from None
    if fmt != CHAT:
        raise FormatError("模型流式响应缺少协议完成事件。", "incomplete_sse")
