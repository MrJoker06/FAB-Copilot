"""Verified, deterministic user-facing Fab Copilot capability catalogue."""
from __future__ import annotations

def build_meta_response(subject: str | None, detail: str, *, runtime_context: dict | None = None) -> tuple[str, tuple[str, ...]]:
    if subject == "identity": return "我是 Fab Copilot，面向 PE / EE 值班工程师。", ()
    if subject == "social": return "你好，请告诉我本班需要处理的问题。", ()
    if subject == "usage_help": return "你可以直接描述目标，例如“分析昨天 CMP 良率”“查找 CMP 划伤 SOP”，或追问“把刚才的证据展开”。", ()
    if subject == "limitations_policy": return "我只执行受控的只读查询；高风险生产动作需要工程师复核。演示数据会明确标记为模拟数据，证据不足时会说明限制。", ()
    if subject == "runtime_status":
        runtime_context = runtime_context or {}
        requested = bool(runtime_context.get("thinking_requested"))
        return (f"本轮 Thinking 请求状态：{'已请求' if requested else '未请求'}；上下文分类始终关闭 Thinking（effective=false），本轮对话回答使用确定性模板（answer effective=false）。", ())
    if subject == "response_review":
        review = (runtime_context or {}).get("previous_metadata")
        if isinstance(review, dict):
            route = (review.get("intent_route") or {}).get("intent") if isinstance(review.get("intent_route"), dict) else None
            context = review.get("context_resolution") if isinstance(review.get("context_resolution"), dict) else {}
            decision = review.get("turn_decision") if isinstance(review.get("turn_decision"), dict) else {}
            if route or context or decision:
                return f"上一轮记录显示路由为 {route or '未知'}，上下文状态为 {context.get('resolution_state', '未记录')}，决策来源为 {decision.get('source', '未记录')}。这只解释已保存元数据，不推测未记录原因。", ()
        return "当前没有足够的上一轮运行元数据可供复盘，因此我不能推测原因。", ()
    if subject == "capabilities":
        tools = (runtime_context or {}).get("available_tools") or {}
        if not tools:
            return "可以继续对话。本轮当前范围内没有可用的数据工具。", ()
        shown = list(tools) if detail == "detailed" else list(tools)[:6]
        text = "当前范围内可用的工具：" + "、".join(tools[name] for name in shown) + "。"
        if len(tools) > len(shown):
            text += f"共 {len(tools)} 项，可追问完整清单。"
        return text, tuple(shown)
    return "你想了解我的身份、具体能力、使用方式、限制，还是当前运行状态？", ()
