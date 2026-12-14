"""Translate the runtime's chat and function contract to a selected HTTP API."""
from __future__ import annotations

import json
from typing import Literal, get_args
from urllib.parse import urlsplit, urlunsplit

ApiFormat = Literal["openai_chat", "openai_responses", "anthropic_messages", "ollama_chat"]
CHAT, RESPONSES, MESSAGES, OLLAMA = get_args(ApiFormat)


def allows_keyless_request(fmt):
    return fmt == OLLAMA


class FormatError(ValueError):
    status = 502
    code = "MODEL_UPSTREAM_ERROR"

    def __init__(self, message, category="protocol"):
        super().__init__(message)
        self.category = category


def api_format(value):
    if value is None:
        return CHAT
    if value not in get_args(ApiFormat):
        raise FormatError("未知 API Format，请检查该模型登记的请求格式。", "configuration")
    return value


def endpoint_url(base, fmt):
    parts = urlsplit(base)
    path = parts.path.rstrip("/")
    if fmt == CHAT:
        suffix, prefix = "chat/completions", ""
    elif fmt == RESPONSES:
        suffix, prefix = "responses", "/v1"
    elif fmt == MESSAGES:
        suffix, prefix = "messages", "/v1"
    elif fmt == OLLAMA:
        suffix, prefix = "chat", "/api"
        if path.endswith("/v1"):
            path = path[:-3]
    else:
        raise FormatError("未知 API Format。")
    if not path.endswith("/" + suffix):
        if prefix and not path.endswith(prefix):
            path += prefix
        path += "/" + suffix
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def object_arguments(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            raise FormatError("模型工具参数须为合法 JSON 对象。", "tool_arguments") from None
    if not isinstance(value, dict):
        raise FormatError("模型工具参数须为 JSON 对象。", "tool_arguments")
    return value


def validate_reply(payload, assistant):
    offered = {t["function"]["name"] for t in payload.get("tools", [])}
    choice = payload.get("tool_choice", "auto")
    forced = choice["function"]["name"] if isinstance(choice, dict) else None
    calls = assistant.get("tool_calls", [])
    if not calls and (payload.get("response_format") or {}).get("type") == "json_object":
        try:
            document = json.loads(assistant.get("content") or "")
        except (TypeError, ValueError):
            document = None
        if not isinstance(document, dict):
            raise FormatError("模型未返回要求的 JSON 对象。", "structured_context")
    if (forced or choice == "required") and not calls:
        raise FormatError("模型未返回请求指定的工具调用。", "tool_call")
    seen = set()
    for call in calls:
        fn = call["function"]
        if choice == "none" or fn["name"] not in offered or (forced and fn["name"] != forced):
            raise FormatError("模型返回了本次请求未允许的工具。", "tool_call")
        if not call.get("id") or call["id"] in seen:
            raise FormatError("模型返回了缺失或重复的工具调用编号。", "tool_call")
        seen.add(call["id"])
        object_arguments(fn["arguments"])


def _content(content, fmt, role):
    if content is None:
        return [] if fmt == MESSAGES else ""
    if isinstance(content, str):
        if fmt == MESSAGES:
            return [{"type": "text", "text": content}] if content else []
        return content
    if not isinstance(content, list):
        raise FormatError("模型消息内容格式无效。")
    blocks = []
    for part in content:
        kind = part.get("type")
        if kind == "text":
            blocks.append({"type": ("output_text" if role == "assistant" else "input_text") if fmt == RESPONSES else "text", "text": part["text"]})
        elif kind == "image_url":
            url = part["image_url"]["url"]
            if fmt == RESPONSES:
                blocks.append({"type": "input_image", "image_url": url})
            elif url.startswith("data:image/") and ";base64," in url:
                media, data = url[5:].split(";base64,", 1)
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": data}})
            else:
                raise FormatError("此 API Format 只接受内嵌图片。", "multimodal")
        else:
            raise FormatError("该消息内容类型尚无对应的 API Format 映射。")
    return blocks


def _messages(messages, fmt, continuations):
    output, systems, calls = [], [], {}
    for message in messages:
        role = message["role"]
        if role in {"system", "developer"} and fmt == MESSAGES:
            if not isinstance(message.get("content"), str):
                raise FormatError("Messages 的系统指令需要文本。")
            systems.append(message["content"])
            continue
        if role == "tool":
            ref = message.get("tool_call_id")
            if ref not in calls:
                raise FormatError("工具结果缺少对应的本轮调用记录。", "tool_call")
            name = calls.pop(ref)
            value = message.get("content", "")
            if fmt == RESPONSES:
                output.append({"type": "function_call_output", "call_id": ref, "output": value})
            elif fmt == OLLAMA:
                output.append({"role": "tool", "tool_name": name, "content": value})
            elif output and output[-1]["role"] == "user":
                output[-1]["content"].append({"type": "tool_result", "tool_use_id": ref, "content": value})
            else:
                output.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": ref, "content": value}]})
            continue
        tool_calls = message.get("tool_calls") or []
        if tool_calls and continuations:
            native = continuations.get(tuple(call["id"] for call in tool_calls))
            if native is not None:
                for call in tool_calls:
                    calls[call["id"]] = call["function"]["name"]
                if fmt == MESSAGES:
                    output.append({"role": "assistant", "content": native})
                else:
                    output.extend(native)
                continue
        content = _content(message.get("content"), fmt, role)
        item = {"role": role, "content": content}
        if fmt == OLLAMA and isinstance(content, list):
            item["content"] = "".join(b["text"] for b in content if b["type"] == "text")
            images = [b["source"]["data"] for b in content if b["type"] == "image"]
            if images:
                item["images"] = images
        if fmt == OLLAMA and message.get("reasoning_content"):
            item["thinking"] = message["reasoning_content"]
        if content or not tool_calls or fmt != RESPONSES:
            output.append(item)
        for call in tool_calls:
            ref, fn = call["id"], call["function"]
            if ref in calls:
                raise FormatError("重复的工具调用编号。", "tool_call")
            calls[ref] = fn["name"]
            args = object_arguments(fn["arguments"])
            if fmt == MESSAGES:
                item["content"].append({"type": "tool_use", "id": ref, "name": fn["name"], "input": args})
            elif fmt == RESPONSES:
                output.append({"type": "function_call", "call_id": ref, "name": fn["name"], "arguments": json.dumps(args, ensure_ascii=False)})
            else:
                item.setdefault("tool_calls", []).append({"function": {"name": fn["name"], "arguments": args}})
    return output, systems


def prepare_request(payload, fmt, *, include_usage=True, continuations=None):
    if fmt == CHAT:
        out = {**payload, "stream": True}
        if include_usage:
            out["stream_options"] = {"include_usage": True}
        return out
    messages, systems = _messages(payload["messages"], fmt, continuations)
    key = "input" if fmt == RESPONSES else "messages"
    out = {"model": payload["model"], key: messages, "stream": True}
    cap = payload.get("max_completion_tokens", payload.get("max_tokens"))
    effort = payload.get("reasoning_effort") or (payload.get("chat_template_kwargs") or {}).get("reasoning_effort")
    formats = payload.get("response_format") or {}
    schema = formats.get("json_schema", {})
    options = {k: payload[k] for k in ("temperature", "top_p", "stop") if k in payload}
    choice = payload.get("tool_choice")
    functions = [t["function"] for t in payload.get("tools", [])]
    if fmt == RESPONSES:
        out["store"] = False
        if "stop" in options:
            raise FormatError("Responses API 不支持 stop 参数。")
        if not effort:
            out.update(options)
        if cap is not None:
            out["max_output_tokens"] = cap
        if formats:
            out["text"] = {"format": {"type": formats["type"], **schema}}
        if effort:
            out["reasoning"] = {"effort": effort}
        if functions:
            out["tools"] = [{"type": "function", **f} for f in functions]
            out["include"] = ["reasoning.encrypted_content"]
        if choice and (functions or choice != "auto"):
            out["tool_choice"] = {"type": "function", "name": choice["function"]["name"]} if isinstance(choice, dict) else choice
    elif fmt == MESSAGES:
        out["max_tokens"] = cap if cap is not None else 1024
        if systems:
            out["system"] = "\n\n".join(systems)
        if effort:
            out["thinking"] = {"type": "adaptive"}
            out["output_config"] = {"effort": effort}
        else:
            out.update({k: v for k, v in options.items() if k != "stop"})
        if options.get("stop"):
            out["stop_sequences"] = options["stop"] if isinstance(options["stop"], list) else [options["stop"]]
        if formats:
            if formats["type"] == "json_object":
                # Messages has a JSON Schema mode but no unconstrained JSON Object mode.
                # A supplied schema is enforced upstream; a generic object is checked on return.
                out["system"] = "\n\n".join([*systems, "Return exactly one valid JSON object without Markdown or surrounding text."])
            elif schema.get("schema"):
                out.setdefault("output_config", {})["format"] = {"type": "json_schema", "schema": schema["schema"]}
            else:
                raise FormatError("Messages 结构化输出需要 json_schema。", "structured_context")
        if effort and (isinstance(choice, dict) or choice == "required"):
            # Adaptive thinking accepts auto, not a forced tool_choice. Constrain
            # the offered tools and validate the original requirement on return.
            if isinstance(choice, dict):
                functions = [f for f in functions if f["name"] == choice["function"]["name"]]
            choice = "auto"
        if functions:
            out["tools"] = [{"name": f["name"], "description": f.get("description", ""), "input_schema": f["parameters"]} for f in functions]
        if choice and functions:
            out["tool_choice"] = {"type": "tool", "name": choice["function"]["name"]} if isinstance(choice, dict) else {"type": "any" if choice == "required" else choice}
    elif fmt == OLLAMA:
        if cap is not None:
            options["num_predict"] = cap
        if options:
            out["options"] = options
        think = payload.get("think", True if effort else None)
        if think is not None:
            out["think"] = think
        if formats:
            out["format"] = schema.get("schema") or "json"
        if isinstance(choice, dict):
            functions = [f for f in functions if f["name"] == choice["function"]["name"]]
        if functions and choice != "none":
            out["tools"] = [{"type": "function", "function": f} for f in functions]
    else:
        raise FormatError("未知 API Format。")
    return out
