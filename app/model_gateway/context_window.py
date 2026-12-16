"""Per-request context fitting for text Chat Completions, independent of model names."""

import json
from contextlib import contextmanager
from contextvars import ContextVar


class ContextWindowExceeded(ValueError):
    code = "MODEL_CONTEXT_WINDOW"
    status = 422


_capture = ContextVar("chat_context_sample", default=None)


@contextmanager
def capture_context_usage():
    sample = {}
    token = _capture.set(sample)
    try:
        yield sample
    finally:
        _capture.reset(token)


def visual_projection(payload, profile):
    """Budget checked image blocks without serializing their base64 into token estimates."""
    bound = (profile or {}).get("_image_token_bound")
    if type(bound) is not int or bound <= 0:
        return payload, 0
    messages, cost = [], 0
    for message in payload.get("messages", ()):
        content = message.get("content")
        if isinstance(content, list):
            text = []
            for block in content:
                if block.get("type") == "image_url":
                    cost += bound
                else:
                    text.append(block)
            message = {**message, "content": text}
        messages.append(message)
    return {**payload, "messages": messages}, cost


def _estimate(payload, shape=None):
    # Include role framing, structured arguments and schemas on the actual wire request.
    # Tokenizers and service templates differ. The server count takes precedence.
    for message in payload.get("messages", ()):
        content = message.get("content")
        if isinstance(content, list) and any(not isinstance(part, dict) or part.get("type") != "text" for part in content):
            return None
    actual = shape(payload) if shape else payload
    fields = {key: actual[key] for key in ("messages", "input", "system", "tools", "tool_choice", "response_format", "functions", "text", "format", "output_config") if key in actual}
    wire = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    ascii_chars = sum(ch.isascii() for ch in wire)
    return (ascii_chars + 2) // 3 + len(wire) - ascii_chars + 4 * len(payload.get("messages", ()))


def _old_exchange(messages):
    # Only discard a completed, plain history turn before a newer user question.
    # Leave all instructions, unfinished turns, tool exchanges and repair prompts intact.
    conversational = [i for i, item in enumerate(messages) if item.get("role") != "system"]
    if len(conversational) < 2:
        return ()
    first, second = conversational[:2]
    pair = (messages[first], messages[second])
    plain = all(isinstance(m.get("content"), str) and not m.get("tool_calls") and not m.get("function_call") for m in pair)
    if plain and [m.get("role") for m in pair] == ["assistant", "user"]:
        return (first,)
    if len(conversational) < 3:
        return ()
    third = conversational[2]
    if ([m.get("role") for m in pair] == ["user", "assistant"]
            and messages[third].get("role") == "user"
            and plain):
        return first, second
    return ()


def fit_context(payload, profile, *, shape=None):
    limit = (profile or {}).get("effective_tokens")
    reduced, image_cost = visual_projection(payload, profile)
    estimate = _estimate(reduced, shape)
    if image_cost and estimate is not None:
        estimate += image_cost
    removed = 0
    if limit is None:
        return payload, estimate, removed
    if estimate is None:
        raise ContextWindowExceeded("本次包含无法估算 token 的非文本输入，无法按已登记的部署窗口发送。")
    output_key = "max_completion_tokens" if "max_completion_tokens" in payload else "max_tokens"
    requested_output = payload.get(output_key)
    # With no caller budget, leave some space when choosing history. The actual
    # maximum can still use all remaining space, including for reasoning models.
    reserve = requested_output if requested_output is not None else min(1024, max(1, limit // 4))
    messages = list(payload["messages"])
    while estimate + reserve > limit and (indices := _old_exchange(messages)):
        for index in reversed(indices):
            del messages[index]
        removed += len(indices)
        reduced, image_cost = visual_projection({**payload, "messages": messages}, profile)
        estimate = _estimate(reduced, shape) + image_cost
    if image_cost and estimate + reserve > limit:
        raise ContextWindowExceeded("图片和问题超出可用窗口，请减少图片或缩短问题。")
    if estimate >= limit:
        raise ContextWindowExceeded("当前问题、必要指令和工具证据已超过登记的部署窗口。请缩小请求范围或选择更大窗口的模型。")
    remaining = limit - estimate
    output_limit = remaining if requested_output is None else min(requested_output, remaining)
    return {**payload, "messages": messages, output_key: output_limit}, estimate, removed


def input_breakdown(prepared, wire):
    messages = prepared["messages"]
    groups = {"system": [], "definitions": wire.get("tools") or wire.get("functions") or [],
              "content": [], "tool": []}
    if wire.get("system"):
        groups["system"].append(wire["system"])
    for item in wire.get("input", wire.get("messages", [])):
        role = item.get("role")
        if role in {"system", "developer"}:
            groups["system"].append(item)
        elif role in {"tool", "function"} or item.get("type") == "function_call_output":
            groups["tool"].append(item)
        elif isinstance(item.get("content"), list):
            remaining = []
            for block in item["content"]:
                if block.get("type") == "tool_result":
                    groups["tool"].append(block)
                else:
                    remaining.append(block)
            if remaining:
                groups["content"].append({**item, "content": remaining})
        else:
            groups["content"].append(item)
    result = {}
    for key, items in groups.items():
        serialized = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
        ascii_chars = sum(ch.isascii() for ch in serialized)
        tokens = (ascii_chars + 2) // 3 + len(serialized) - ascii_chars if items else 0
        if key == "content" and any(isinstance(m.get("content"), list) and
                any(part.get("type") != "text" for part in m["content"]) for m in messages):
            tokens = None
        count = len(items)
        if key == "content":
            count = sum(m.get("role") in {"assistant", "user"} for m in messages)
        result[key] = {"count": count, "tokens": tokens}
    return result


def record_context_usage(profile, estimate, removed, usage, *, rejected=False, breakdown=None):
    sample = _capture.get()
    if sample is None or not profile:
        return
    measured = usage.get("prompt_tokens") if isinstance(usage, dict) else None
    # Some compatible servers use zero as a placeholder even for a non-empty chat.
    reported = type(measured) is int and measured > 0
    source = "reported" if reported else "estimated" if estimate is not None else "unknown"
    usage = usage or {}
    output = usage.get("completion_tokens")
    details = usage.get("completion_tokens_details")
    reasoning = details.get("reasoning_tokens") if isinstance(details, dict) else None
    sample.clear()
    sample.update(output_tokens=output if type(output) is int and output >= 0 else None,
                  reasoning_tokens=reasoning if type(reasoning) is int and reasoning >= 0 else None,
                  input_breakdown=breakdown)
    sample.update({k: v for k, v in profile.items() if k != "_image_token_bound"}, input_tokens=measured if reported else estimate,
                  source="not_sent" if rejected else source,
                  trimmed_messages=removed)
