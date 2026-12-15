"""Public model capability contract shared by the model registry and storage migration."""

from __future__ import annotations

import re

MODEL_CAPABILITY_DEFAULTS = {
    "streaming": True,
    "tool_calls": True,
    "thinking": False,
    "native_multimodal": False,
}

THINKING_EFFORTS = ("off", "low", "medium", "high", "xhigh")
THINKING_DIALECTS = ("qwen", "deepseek", "openai")
THINKING_DEFAULT_OPTIONS = {
    "qwen": ("low", "medium", "xhigh"),
    "deepseek": ("low", "medium", "high"),
    "openai": ("low", "medium", "high"),
}
THINKING_DEFAULT_EFFORT = {
    "qwen": "xhigh",
    "deepseek": "high",
    "openai": "high",
}


def validated_controls(raw, fmt, dialect):
    """Validate deployment metadata separately from the subset released to users."""
    if not isinstance(raw, dict) or set(raw) != {"values", "default"}:
        raise ValueError("能力 JSON 需要 values 和 default")
    values = raw["values"]
    if values == [] and raw["default"] is None:
        return {"values": [], "default": None}
    if not isinstance(values, list) or not 1 <= len(values) <= 16:
        raise ValueError("values 需要 1 至 16 个选项")
    if any(type(v) not in (str, bool) for v in values) or len(set(values)) != len(values):
        raise ValueError("能力值类型无效或重复")
    if type(raw["default"]) not in (str, bool) or raw["default"] not in values:
        raise ValueError("服务默认值必须属于 values")
    names = [v for v in values if isinstance(v, str)]
    if names:
        if True in values or any(not re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", v) or v in {"off", "on"} for v in names):
            raise ValueError("命名档位与开关值不匹配")
        if False in values and fmt != "ollama_chat" and dialect != "deepseek":
            raise ValueError("此接口未声明显式关闭参数")
        if dialect == "qwen" and "high" in names and "xhigh" in names:
            raise ValueError("此 Qwen 模板的 high 和 xhigh 对应同一请求")
    elif True in values and not (fmt == "ollama_chat" or fmt == "openai_chat" and dialect in ("qwen", "deepseek")):
        raise ValueError("此请求格式未配置布尔开关")
    return {"values": list(values), "default": raw["default"]}


def control_key(value):
    if isinstance(value, bool):
        return "on" if value else "off"
    return value


def normalize_capabilities(value: object | None) -> dict:
    """Preserve extension keys while providing the complete public contract."""
    source = value if isinstance(value, dict) else {}
    normalized = dict(source)
    for key, default in MODEL_CAPABILITY_DEFAULTS.items():
        normalized[key] = (
            source.get(key) if isinstance(source.get(key), bool) else default
        )
    return normalized


def infer_thinking_dialect(
    capabilities: dict | None, provider: str = "", provider_model: str = ""
) -> str:
    """Resolve the provider wire dialect used for per-request reasoning controls."""
    source = capabilities if isinstance(capabilities, dict) else {}
    if source.get("api_format", "openai_chat") != "openai_chat":
        # Native formats convert the unmodified effort in their own wire encoder.
        return "openai"
    declared = source.get("reasoning_dialect")
    if declared in THINKING_DIALECTS:
        return str(declared)
    if provider == "deepseek":
        return "deepseek"
    if "qwen" in str(provider_model).lower():
        return "qwen"
    return "openai"


def thinking_settings(
    capabilities: object | None,
    *,
    provider: str = "",
    provider_model: str = "",
) -> dict:
    """Return the public default effort and the subset users may choose.

    Explicit deployment controls list every released value. Legacy declarations
    retain their implicit off option and original wire conventions.
    """
    source = normalize_capabilities(capabilities)
    dialect = infer_thinking_dialect(source, provider, provider_model)
    controls = source.get("thinking_controls")
    if controls is not None:
        fmt = source.get("api_format", "openai_chat")
        mode = "toggle" if True in controls["values"] else "levels"
        wire = ("ollama_" + mode if fmt == "ollama_chat" else
                dialect + "_toggle" if mode == "toggle" else dialect)
        if not source["thinking"]:
            wire = "ollama_default" if fmt == "ollama_chat" else "service_default"
        options = source.get("thinking_effort_options", []) if source["thinking"] else []
        return {"thinking": bool(options), "options": options,
                "effort": source.get("thinking_effort", "off") if options else "off",
                "dialect": wire, "explicit_controls": True}
    legacy_wire = "ollama_toggle" if source.get("api_format") == "ollama_chat" else dialect
    if not source.get("thinking", False):
        return {
            "thinking": False,
            "effort": "off",
            "options": [],
            "dialect": legacy_wire,
        }
    declared_options = source.get("thinking_effort_options")
    candidates = (
        [item for item in declared_options if item in THINKING_EFFORTS[1:]]
        if isinstance(declared_options, list)
        else []
    )
    options: list[str] = []
    for item in candidates:
        if item not in options:
            options.append(item)
    if not options:
        options = list(THINKING_DEFAULT_OPTIONS[dialect])
    default = source.get("thinking_effort")
    if default not in options and default != "off":
        default = (
            THINKING_DEFAULT_EFFORT[dialect]
            if THINKING_DEFAULT_EFFORT[dialect] in options
            else options[-1]
        )
    return {
        "thinking": True,
        "effort": default,
        "options": options,
        "dialect": legacy_wire,
    }


def normalize_capability_declaration(
    capabilities: dict, *, provider: str = "", provider_model: str = ""
) -> dict:
    """Validate an administrator declaration and keep the optional thinking keys."""
    if not isinstance(capabilities, dict):
        raise ValueError("能力配置格式不正确")
    source = normalize_capabilities(capabilities)
    extras = {
        key: capabilities[key]
        for key in (
            "thinking_effort",
            "thinking_effort_options",
            "reasoning_dialect",
        )
        if key in capabilities and capabilities[key] is not None
    }
    controls = capabilities.get("thinking_controls")
    if controls is not None:
        fmt = capabilities.get("api_format", "openai_chat")
        dialect = infer_thinking_dialect(capabilities, provider, provider_model)
        controls = validated_controls(controls, fmt, dialect)
        allowed = [control_key(v) for v in controls["values"]]
        opened = extras.get("thinking_effort_options", [])
        default = extras.get("thinking_effort", "off")
        if not isinstance(opened, list) or any(v not in allowed for v in opened) or len(opened) != len(set(opened)):
            raise ValueError("开放给工程师的档位必须属于服务能力范围")
        if source["thinking"] and (not any(v != "off" for v in opened) or default not in opened):
            raise ValueError("默认思考档位必须属于开放给工程师的档位")
        if not source["thinking"] and (opened or default != "off"):
            raise ValueError("未启用思考控制时不能指定开放档位")
        extras["thinking_controls"] = controls
    if controls is None and "thinking_effort" in extras and extras["thinking_effort"] not in THINKING_EFFORTS:
        raise ValueError("思考档位不正确")
    if controls is None and "thinking_effort_options" in extras:
        options = extras["thinking_effort_options"]
        if not isinstance(options, list) or not all(
            item in THINKING_EFFORTS[1:] for item in options
        ):
            raise ValueError("可选思考档位不正确")
        extras["thinking_effort_options"] = list(dict.fromkeys(options))
    if "reasoning_dialect" in extras and extras["reasoning_dialect"] not in THINKING_DIALECTS:
        raise ValueError("Reasoning Parameters 配置不正确")
    declaration = {key: source[key] for key in MODEL_CAPABILITY_DEFAULTS}
    declaration.update(extras)
    for key in ("model_context_tokens", "deployment_context_tokens"):
        limit = capabilities.get(key)
        if limit is not None:
            if type(limit) is not int or not 1 <= limit <= 2_147_483_647:
                raise ValueError("上下文窗口须为正整数 token 数")
            declaration[key] = limit
    if ("model_context_tokens" in declaration and "deployment_context_tokens" in declaration
            and declaration["deployment_context_tokens"] > declaration["model_context_tokens"]):
        raise ValueError("部署窗口不能超过模型标称上限")
    if not declaration["thinking"]:
        declaration["thinking_effort"] = "off"
        declaration["thinking_effort_options"] = []
    elif controls is None:
        declared_effort = extras.get("thinking_effort")
        declared_options = extras.get("thinking_effort_options")
        if declared_options is not None and not declared_options:
            raise ValueError("至少选择一个思考档位")
        if (
            declared_effort not in (None, "off")
            and declared_options is not None
            and declared_effort not in declared_options
        ):
            raise ValueError("默认思考档位不在可选档位中")
        fmt = capabilities.get("api_format", "openai_chat")
        settings = thinking_settings(
            {**declaration, "api_format": fmt}, provider=provider, provider_model=provider_model
        )
        declaration["thinking_effort"] = settings["effort"]
        declaration["thinking_effort_options"] = settings["options"]
        if fmt == "openai_chat":
            declaration["reasoning_dialect"] = settings["dialect"]
    return declaration


__all__ = [
    "MODEL_CAPABILITY_DEFAULTS",
    "THINKING_DIALECTS",
    "THINKING_DEFAULT_EFFORT",
    "THINKING_DEFAULT_OPTIONS",
    "THINKING_EFFORTS",
    "infer_thinking_dialect",
    "normalize_capabilities",
    "normalize_capability_declaration",
    "thinking_settings",
]
