"""Final answer result assembly for normal and deterministic-ready paths."""

from __future__ import annotations

from typing import Any


def not_applicable_retrieval_decision() -> dict[str, Any]:
    """Return the stable retrieval payload used when retrieval was not attempted."""
    return {
        "state": "NOT_APPLICABLE",
        "reason": None,
        "attempted_scopes": [],
        "attempts": [],
        "selected_reference_ids": [],
        "source_counts": {"knowledge": 0, "case": 0},
        "rewritten_query": None,
        "assumptions": [],
        "model_knowledge_allowed": False,
        "disclosure": None,
    }


def build_result(
    answer: str,
    synthesis_report: Any,
    *,
    trace: list[dict],
    sources: dict[str, dict],
    intent_route: Any,
    connection: Any,
    total_usage: dict[str, int],
    route_payload: dict,
    result_metadata: dict,
    plan_payload: dict,
    loop_guard: Any,
    evidence_validation: Any,
    answer_contract: Any,
    context_resolution: Any,
    knowledge_fallback: dict,
    retrieval_decision_payload: dict,
    thinking: bool,
    thinking_answer_effective: bool,
    turn_decision: Any,
) -> dict:
    """Build the normal model result using the state visible at invocation time."""
    retrieval_decision_payload = retrieval_decision_payload or not_applicable_retrieval_decision()
    cited_references = {
        reference
        for reference in synthesis_report.source_refs
        if not reference.startswith("TOOL:")
    }
    if intent_route.intent == "general_knowledge":
        cited_references.update(retrieval_decision_payload["selected_reference_ids"])
    return {
        "answer": answer,
        "tool_trace": trace,
        "sources": [
            source
            for reference, source in sources.items()
            if reference in cited_references
        ],
        "mode": "deepseek",
        "model": connection.model,
        "usage": total_usage,
        "intent_route": route_payload,
        **result_metadata,
        "execution_plan": plan_payload,
        "loop_guard": loop_guard.summary(),
        "evidence_validation": evidence_validation.to_dict(),
        "answer_contract": answer_contract.to_dict(),
        "answer_synthesis": synthesis_report.to_dict(),
        "context_resolution": context_resolution.to_dict(),
        "knowledge_fallback": knowledge_fallback,
        "retrieval_decision": retrieval_decision_payload,
        "thinking_policy": {
            "requested": thinking,
            "context_effective": False,
            "answer_effective": thinking_answer_effective,
        },
        "turn_decision": turn_decision.to_dict(),
    }


def offline_knowledge_view(result: dict, sources: dict[str, dict]) -> None:
    """Present authorized search excerpts separately from unverified model conclusions."""
    steps = result["tool_trace"]
    if not steps or any(step.get("tool") != "search_knowledge" for step in steps):
        return
    if any(step.get("status") != "ok" for step in steps):
        denied = any(step.get("error_code") == "POLICY_DENIED" for step in steps)
        result["answer"] = ("当前账号无权查询这些资料。" if denied else
                            "本次知识查询未完成，请检查来源状态或稍后重试。")
        return
    if not sources:
        result["answer"] = "本次在可见范围内未找到符合条件的资料。"
        return
    if (result["evidence_validation"].get("status") != "validated" or
            any(not s.get("knowledge_source_id") for s in sources.values())):
        return
    lines = ["模型综合不可用。以下为已检索的资料摘录，历史案例仅供参考。"]
    visible = []
    for ref, source in list(sources.items())[:5]:
        excerpt = " ".join(str(source.get("excerpt") or "").split())
        if not excerpt:
            continue
        # Do not render instructions or forged citations embedded in upstream snippets.
        snippet = excerpt.translate(str.maketrans("[]*`", "［］＊｀"))
        lines.append(f"「{snippet[:300]}{'…' if len(snippet) > 300 else ''}」 [来源 {ref}]")
        visible.append({k: source[k] for k in (
            "reference_id", "source_type", "chunk_id", "case_id", "knowledge_source_id",
            "source", "section", "version", "title", "page_number") if k in source})
    if visible:
        result.update(answer="\n\n".join(lines), sources=visible)


def build_ready_model_unavailable_result(
    answer: str,
    synthesis_report: Any,
    *,
    sources: dict[str, dict] | None = None,
    trace: list[dict],
    route_payload: dict,
    result_metadata: dict,
    plan_payload: dict,
    loop_guard: Any,
    evidence_validation: Any,
    answer_contract: Any,
    context_resolution: Any,
    thinking: bool,
    turn_decision: Any,
    selected_model_id: str,
    fallback_reason: str,
    model_health: dict[str, Any],
    usage: dict[str, int],
) -> dict:
    """Build the complete ready-plan response when a model request is unavailable."""
    result = {
        "answer": answer,
        "tool_trace": trace,
        "sources": [],
        "mode": "deterministic-fallback",
        "model": "local-rules",
        "usage": usage,
        "intent_route": route_payload,
        **result_metadata,
        "execution_plan": plan_payload,
        "loop_guard": loop_guard.summary(),
        "evidence_validation": evidence_validation.to_dict(),
        "answer_contract": answer_contract.to_dict(),
        "answer_synthesis": synthesis_report.to_dict(),
        "context_resolution": context_resolution.to_dict(),
        "knowledge_fallback": {"used": False, "reason": None, "disclosure": None},
        "retrieval_decision": not_applicable_retrieval_decision(),
        "thinking_policy": {
            "requested": thinking,
            "context_effective": False,
            "answer_effective": False,
        },
        "turn_decision": turn_decision.to_dict(),
        "model_health": {
            "requested_model_id": selected_model_id,
            "fallback_reason": fallback_reason,
            **model_health,
        },
        "execution_mode": "deterministic_ready_plan",
        "model_tool_selection_calls": 0,
    }
    if sources is not None:
        offline_knowledge_view(result, sources)
    return result
