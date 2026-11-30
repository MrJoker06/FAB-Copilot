from __future__ import annotations

import asyncio
import json
import unittest
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from app.agent_runtime import service as agent_module
from app.evidence.answer_synthesizer import (
    MODEL_KNOWLEDGE_DISCLOSURE,
    MODEL_KNOWLEDGE_REF,
    REQUIRED_SECTIONS,
    SUBMIT_ANALYSIS_TOOL,
    _select_presentation,
    create_answer_contract,
    synthesizer_system_message,
    synthesize_legacy_answer,
    synthesize_submission,
)
from app.planning_runtime.playbooks import select_playbook
from app.evidence.validator import EvidenceObservation
from app.bootstrap.evidence_assembly import validate_evidence
from app.intent_runtime.routing import route_question
from app.planning_runtime.service import create_execution_plan


def _context(question: str):
    route = route_question(question, current_date=date(2026, 7, 18))
    selection = select_playbook(route)
    plan = create_execution_plan(question, route, selection)
    return selection, plan


def _observation(plan, tool: str, result):
    step = next(item for item in plan.steps if item.tool == tool)
    return EvidenceObservation(tool, dict(step.parameters), "success", result)


def _supported_yield_contract():
    selection, plan = _context("最近四周良率下降")
    observations = [
        _observation(plan, "get_fab_overview", {
            "start": "2026-06-21", "end": "2026-07-18", "lots": 160,
            "wafers": 4000, "yield_pct": 91.2,
        }),
        _observation(plan, "get_yield_trend", [
            {"period": "2026-25", "week_start": "2026-06-22", "lots": 40, "yield_pct": 92.0},
            {"period": "2026-26", "week_start": "2026-06-29", "lots": 40, "yield_pct": 91.5},
        ]),
        _observation(plan, "query_manufacturing_data", [
            {"product": "Nova-P1", "technology_nm": 28, "lots": 80, "wafers": 2000, "yield_pct": 90.8},
        ]),
        _observation(plan, "get_defect_pareto", [
            {"defect_type": "Particle", "process_steps": "CLEAN,CVD", "defect_count": 120,
             "affected_lots": 44, "share_pct": 24.0},
        ]),
        _observation(plan, "search_knowledge", [{
            "reference_id": "KB-1", "source_type": "knowledge", "source": "良率分析规范",
            "retrieval": {"confidence": "medium"},
        }]),
    ]
    # These rendering/support unit fixtures explicitly retain the old policy;
    # production-v2 policy behavior is covered independently, without changing
    # this fixture's presentation and limitation-budget expectations.
    validation = validate_evidence(plan, selection.selected_playbook, observations, policy_version="1.2.0")
    sources = [{
        "reference_id": "KB-1", "source_type": "knowledge", "source": "良率分析规范",
        "section": "产品分层", "chunk_id": 1,
    }]
    return create_answer_contract(validation, sources), sources


def _structured_claim(contract, reference: str, statement: str, **extra):
    metadata = contract.source_semantics[reference]
    return {
        "statement": statement,
        "evidence_refs": [reference],
        "claim_kind": metadata["kind"],
        "semantic_id": metadata["semantic_id"],
        "scope": metadata["scope"],
        "time_range": {"start": metadata["start"], "end": metadata["end"]},
        "grain": metadata["grain"],
        "claim_role": metadata["scope_role"],
        **extra,
    }


class AnswerSynthesizerTests(unittest.TestCase):
    def test_submit_analysis_schema_accepts_v2_shape_without_legacy_metadata(self):
        properties = SUBMIT_ANALYSIS_TOOL["function"]["parameters"]["properties"]
        self.assertEqual(properties["analysis_protocol_version"]["enum"], ["2.0"])
        self.assertNotIn("required", properties["conclusion_claim"])
        fact_required = properties["facts"]["items"]["required"]
        self.assertEqual(fact_required, ["statement", "evidence_refs"])
        inference = properties["inferences"]["items"]
        self.assertEqual(inference["required"], ["statement"])
        self.assertTrue({"fact_indices", "basis", "uncertainty", "scope", "time_range", "claim_role"} <= set(inference["properties"]))

    def test_v2_prompt_scopes_conclusion_protocol_separately_from_legacy_metadata(self):
        contract, _ = _supported_yield_contract()
        prompt = synthesizer_system_message(contract)
        self.assertIn("conclusion_claim 必须引用已验证综合推断的 inference_indices", prompt)
        self.assertIn("目标 scope、time_range、claim_role", prompt)
        self.assertIn("仅当省略 analysis_protocol_version、使用旧协议时", prompt)

    def test_model_knowledge_prompt_uses_legacy_fallback_not_v2_manufacturing_protocol(self):
        selection, plan = _context("查询 GaN 与 Si 器件工艺差异 SOP")
        contract = create_answer_contract(
            validate_evidence(plan, selection.selected_playbook, []),
            allow_model_knowledge_fallback=True,
        )
        prompt = synthesizer_system_message(contract)
        self.assertIn("省略 analysis_protocol_version", prompt)
        self.assertIn("不要提交 TOOL:Sxx、fact_indices 或 inference_indices", prompt)
        self.assertNotIn("使用 analysis_protocol_version=2.0", prompt)
        self.assertNotIn("旧协议时，制造域", prompt)

    def test_claim_level_support_keeps_observed_yield_when_root_cause_is_missing(self):
        selection, plan = _context("最近四周良率下降")
        overview = _observation(plan, "get_fab_overview", {
            "start": "2026-06-21", "end": "2026-07-18", "lots": 160,
            "wafers": 4000, "yield_pct": 91.2,
        })
        trend = _observation(plan, "get_yield_trend", [
            {"period": "2026-25", "week_start": "2026-06-22", "lots": 40, "yield_pct": 92.0},
            {"period": "2026-26", "week_start": "2026-06-29", "lots": 40, "yield_pct": 91.5},
        ])
        product = _observation(plan, "query_manufacturing_data", [
            {"product": "Nova-P1", "technology_nm": 28, "lots": 80, "wafers": 2000, "yield_pct": 90.8},
        ])
        missing_cause = _observation(plan, "get_defect_pareto", [])
        validation = validate_evidence(plan, selection.selected_playbook, [overview, trend, product, missing_cause])
        contract = create_answer_contract(validation)
        yield_ref, cause_ref = "TOOL:S02", "TOOL:S04"
        payload = {
            "conclusion": "良率下降已得到当前观测证实。",
            "conclusion_evidence_refs": [yield_ref],
            "conclusion_claim": _structured_claim(contract, yield_ref, "良率下降已得到当前观测证实。"),
            "facts": [_structured_claim(contract, yield_ref, "当前总体良率为 91.2%。")],
            "inferences": [_structured_claim(contract, cause_ref, "缺陷记录足以解释良率下降。")],
            "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
        }

        result = synthesize_submission(payload, replace(contract, presentation="report"))

        self.assertIn("良率下降已得到当前观测证实", result.answer)
        self.assertIn("当前总体良率为 91.2%", result.answer)
        self.assertNotIn("缺陷记录足以解释良率下降", result.answer)
        support = {(item["category"], item["statement"]): item["support"] for item in result.report.claim_support}
        self.assertEqual(support[("conclusion", "良率下降已得到当前观测证实。")], "supported")
        self.assertEqual(support[("inference", "缺陷记录足以解释良率下降。")], "unsupported")

    def test_invalid_or_conflicted_reference_cannot_become_confirmed_fact(self):
        contract, sources = _supported_yield_contract()
        ref = "TOOL:S01"
        conflicted = replace(contract, reference_evidence={
            **(contract.reference_evidence or {}),
            ref: {
                "evidence_ids": ("YLD-01",), "statuses": {"YLD-01": "covered"},
                "risk_codes": (), "critical_risk_codes": (), "conflict_codes": ("fact_conflict",),
            },
        })
        payload = {
            "conclusion": "当前良率需要复核。", "conclusion_evidence_refs": [ref],
            "conclusion_claim": _structured_claim(conflicted, ref, "当前良率需要复核。"),
            "facts": [
                _structured_claim(conflicted, ref, "冲突的良率事实。"),
                {**_structured_claim(conflicted, ref, "混合引用的良率事实。"), "evidence_refs": [ref, "BAD-REF"]},
            ],
            "inferences": [], "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
        }

        result = synthesize_submission(payload, conflicted, sources)

        self.assertNotIn("## 已确认事实\n- 冲突的良率事实", result.answer)
        self.assertIn("冲突的良率事实", result.answer)
        self.assertIn("当前证据未能验证模型提交的结论", result.answer)
        self.assertNotIn("没有以一致范围支持", result.answer)
        self.assertEqual(result.report.invalid_source_refs, ("BAD-REF",))
        facts = [item for item in result.report.claim_support if item["category"] == "fact"]
        self.assertTrue(all(item["support"] == "unsupported" for item in facts))

    def test_partial_and_structured_mismatch_are_audited_as_unsupported(self):
        selection, plan = _context("最近四周良率下降")
        overview = _observation(plan, "get_fab_overview", {
            "start": "2026-06-21", "end": "2026-07-18", "lots": 160,
            "wafers": 4000, "yield_pct": 91.2,
        })
        contract = create_answer_contract(validate_evidence(plan, selection.selected_playbook, [overview]))
        ref = "TOOL:S01"
        invalid_time = _structured_claim(contract, ref, "范围或时间错误的声明。")
        invalid_time["time_range"] = {"start": "2020-01-01", "end": "2020-01-02"}
        payload = {
            "conclusion": "部分证据支持该结论。", "conclusion_evidence_refs": [ref],
            "conclusion_claim": _structured_claim(contract, ref, "部分证据支持该结论。"),
            "facts": [_structured_claim(contract, ref, "字段不完整的良率事实。"), invalid_time],
            "inferences": [], "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
        }

        result = synthesize_submission(payload, contract)

        self.assertNotIn("事实：字段不完整的良率事实", result.answer)
        facts = [item for item in result.report.claim_support if item["category"] == "fact"]
        self.assertTrue(all(item["support"] == "unsupported" for item in facts))
        self.assertTrue(any("字段不完整" in "".join(item["reasons"]) for item in facts))
        self.assertTrue(any("结构化语义" in "".join(item["reasons"]) for item in facts))

    def test_mixed_valid_and_invalid_reference_fails_without_other_conflict(self):
        contract, sources = _supported_yield_contract()
        ref = "TOOL:S01"
        claim = _structured_claim(contract, ref, "混合引用不能确认为事实。")
        claim["evidence_refs"] = [ref, "BAD-REF"]
        payload = {
            "conclusion": "当前观测需要复核。", "conclusion_evidence_refs": [ref],
            "conclusion_claim": _structured_claim(contract, ref, "当前观测需要复核。"),
            "facts": [claim], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }

        result = synthesize_submission(payload, contract, sources)

        fact = next(item for item in result.report.claim_support if item["category"] == "fact")
        self.assertEqual(fact["support"], "unsupported")
        self.assertIn("未许可引用", "".join(fact["reasons"]))
        self.assertEqual(result.report.invalid_source_refs, ("BAD-REF",))

    def test_real_conflict_only_demotes_claims_that_depend_on_conflicted_evidence(self):
        selection, plan = _context("分析 CMP-03 最近7天 Cpk 不合格")
        capability = _observation(plan, "get_process_capability", [
            {"equipment_id": "CMP-03", "samples": 80, "mean_value": 100.0, "sigma": 1.0,
             "cpk": 1.1, "metric_name": "Thickness", "metric_unit": "nm", "spec_lsl": 95.0, "spec_usl": 105.0},
            {"equipment_id": "CMP-03", "samples": 80, "mean_value": 100.0, "sigma": 1.0,
             "cpk": 1.1, "metric_name": "Thickness", "metric_unit": "nm", "spec_lsl": 94.0, "spec_usl": 106.0},
        ])
        excursions = _observation(plan, "get_recent_excursions", [{
            "run_time": "2026-07-17", "lot_id": "L-1", "process_step": "CMP", "equipment_id": "CMP-03",
            "excursion_code": "E-1", "measurement_name": "ScratchCount", "measurement_value": 99.0,
            "measurement_unit": "nm", "spec_lsl": 95.0, "spec_usl": 105.0,
        }])
        contract = create_answer_contract(validate_evidence(plan, selection.selected_playbook, [capability, excursions]))
        payload = {
            "conclusion": "异常记录需要进一步复核。", "conclusion_evidence_refs": ["TOOL:S02"],
            "conclusion_claim": _structured_claim(contract, "TOOL:S02", "异常记录需要进一步复核。"),
            "facts": [
                _structured_claim(contract, "TOOL:S01", "冲突规格下的 Cpk 为 1.1。"),
                _structured_claim(contract, "TOOL:S02", "CMP-03 存在已记录异常。"),
            ],
            "inferences": [],
            "hypotheses": [{"statement": "补充范围信息", "evidence_refs": [], "verification": "冲突规格下的 Cpk 为 1.1。"}],
            "recommendations": [
                {"action": "复核规格", "rationale": "冲突规格下的 Cpk 为 1.1。", "requires_review": True},
                {"action": "核对现有记录", "rationale": "口径待确认", "requires_review": True},
            ],
            "limitations": ["冲突规格下的 Cpk 为 1.1。", "需确认生效范围"], "source_refs": [],
        }

        result = synthesize_submission(payload, contract, status="structured")

        support = {item["statement"]: item["support"] for item in result.report.claim_support if item["category"] == "fact"}
        self.assertEqual(support["冲突规格下的 Cpk 为 1.1。"], "unsupported")
        self.assertEqual(support["CMP-03 存在已记录异常。"], "supported")
        self.assertIn("CMP-03 存在已记录异常", result.answer)
        self.assertNotIn("冲突规格下的 Cpk 为 1.1。", result.answer)
        self.assertIn("核对现有记录", result.answer)
        self.assertIn("需确认生效范围", result.answer)

    def test_v2_direct_facts_fill_only_known_metadata_and_composite_derives_refs(self):
        contract, _ = _supported_yield_contract()
        scope = {"equipment_ids": ("EQ-1",)}
        semantics = {
            ref: {
                "kind": "metric", "semantic_id": semantic, "grain": "equipment_signal",
                "scope": scope, "start": "2026-07-01", "end": "2026-07-07",
                "filter_provenance": "fixed_report", "scope_role": role,
            }
            for ref, semantic, role in (
                ("TOOL:S01", "equipment_alarm_count", "primary"),
                ("TOOL:S02", "equipment_throughput", "primary"),
                ("TOOL:S03", "equipment_alarm_count", "context_only"),
            )
        }
        evidence = {
            ref: {"statuses": {"E-1": "covered"}, "risk_codes": (), "critical_risk_codes": (), "conflict_codes": ()}
            for ref in semantics
        }
        contract = replace(
            contract, primary_scope_type="equipment", primary_scope_labels=("EQ-1",),
            permitted_source_refs=tuple(semantics), source_semantics=semantics,
            source_scope_roles={ref: item["scope_role"] for ref, item in semantics.items()},
            reference_evidence=evidence,
        )
        fact = lambda statement, ref, semantic: {
            "statement": statement, "evidence_refs": [ref], "semantic_id": semantic,
            "scope": scope, "time_range": {"start": "2026-07-01", "end": "2026-07-07"},
            "claim_role": "primary",
        }
        payload = {
            "analysis_protocol_version": "2.0", "conclusion": "EQ-1 需要优先检查设备稳定性。",
            "conclusion_evidence_refs": [], "conclusion_claim": {
                "inference_indices": [0], "scope": scope,
                "time_range": {"start": "2026-07-01", "end": "2026-07-07"}, "claim_role": "primary",
            },
            "facts": [
                fact("告警增加。", "TOOL:S01", "equipment_alarm_count"),
                fact("吞吐下降。", "TOOL:S02", "equipment_throughput"),
            ],
            "inferences": [{
                "statement": "应优先排查设备稳定性。", "fact_indices": [0, 1],
                "basis": "告警增加与吞吐下降在同一设备和时间窗内同时出现。",
                "uncertainty": "这仅支持排查优先级，不证明根因。",
                "scope": scope, "time_range": {"start": "2026-07-01", "end": "2026-07-07"},
                "claim_role": "primary",
            }],
            "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
        }

        result = synthesize_submission(payload, contract)

        inference = next(item for item in result.report.claim_support if item["category"] == "inference")
        self.assertEqual(inference["support"], "supported")
        self.assertEqual(inference["evidence_refs"], ("TOOL:S01", "TOOL:S02"))
        self.assertEqual(result.report.analysis_protocol_version, "2.0")
        self.assertEqual(result.report.schema_version, "1.3")
        self.assertIn("不确定性：这仅支持排查优先级", result.answer)
        self.assertNotIn("claim_kind", result.answer)

        wrong_scope = {**payload, "inferences": [{
            **payload["inferences"][0], "scope": {"equipment_ids": ("EQ-2",)},
        }]}
        rejected_scope = synthesize_submission(wrong_scope, contract)
        scope_support = next(item for item in rejected_scope.report.claim_support if item["category"] == "inference")
        self.assertEqual(scope_support["support"], "unsupported")
        self.assertIn("目标范围", "".join(scope_support["reasons"]))

        wrong_indices = {**payload, "inferences": [{
            **payload["inferences"][0], "fact_indices": [0, 1, "bad"],
        }]}
        rejected_indices = synthesize_submission(wrong_indices, contract)
        index_support = next(item for item in rejected_indices.report.claim_support if item["category"] == "inference")
        self.assertEqual(index_support["support"], "unsupported")
        self.assertIn("整数数组", "".join(index_support["reasons"]))

        wrong_conclusion_scope = {**payload, "conclusion_claim": {
            **payload["conclusion_claim"], "scope": {"equipment_ids": ("EQ-2",)},
        }}
        rejected_conclusion_scope = synthesize_submission(wrong_conclusion_scope, contract)
        conclusion_scope_support = next(item for item in rejected_conclusion_scope.report.claim_support if item["category"] == "conclusion")
        self.assertEqual(conclusion_scope_support["support"], "unsupported")
        self.assertIn("范围", "".join(conclusion_scope_support["reasons"]))

        invalid_conclusion_ref = {**payload, "conclusion_evidence_refs": ["BAD-REF"]}
        rejected_conclusion_ref = synthesize_submission(invalid_conclusion_ref, contract)
        conclusion_ref_support = next(item for item in rejected_conclusion_ref.report.claim_support if item["category"] == "conclusion")
        self.assertEqual(conclusion_ref_support["support"], "unsupported")
        self.assertIn("未许可", "".join(conclusion_ref_support["reasons"]))

        unknown_protocol = {**payload, "analysis_protocol_version": "99.0"}
        rejected_protocol = synthesize_submission(unknown_protocol, contract)
        conclusion = next(item for item in rejected_protocol.report.claim_support if item["category"] == "conclusion")
        self.assertEqual(conclusion["support"], "unsupported")
        self.assertIn("不支持", "".join(conclusion["reasons"]))

        incompatible = {**payload, "facts": [
            fact("告警增加。", "TOOL:S01", "equipment_alarm_count"),
            fact("背景告警。", "TOOL:S03", "equipment_alarm_count"),
        ]}
        rejected = synthesize_submission(incompatible, contract)
        support = next(item for item in rejected.report.claim_support if item["category"] == "inference")
        self.assertEqual(support["support"], "unsupported")
        self.assertIn("未验证", "".join(support["reasons"]))

    def test_contract_permits_every_advertised_step_reference(self):
        contract, _ = _supported_yield_contract()

        self.assertTrue(set(contract.source_semantics) <= set(contract.permitted_source_refs))

    def test_v2_fact_reports_unpermitted_and_untraced_references(self):
        contract, _ = _supported_yield_contract()
        unpermitted = synthesize_submission({
            "analysis_protocol_version": "2.0", "conclusion": "", "conclusion_evidence_refs": [],
            "conclusion_claim": {}, "facts": [{
                "statement": "总体良率为 91.2%。", "evidence_refs": ["TOOL:S99"],
            }], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }, contract)
        fact = next(item for item in unpermitted.report.claim_support if item["category"] == "fact")
        self.assertEqual(fact["support"], "unsupported")
        self.assertIn("含未许可引用", "".join(fact["reasons"]))

        semantics = {
            "TOOL:S09": {
                "kind": "metric", "semantic_id": "final_wafer_yield", "grain": "fab",
                "scope": {"fab_ids": ("FAB",)}, "start": "2026-06-21", "end": "2026-07-18",
                "filter_provenance": "fixed_report", "scope_role": "primary",
            },
        }
        untraced = replace(
            contract, permitted_source_refs=("TOOL:S09",), source_semantics=semantics,
            reference_evidence={},
        )
        result = synthesize_submission({
            "analysis_protocol_version": "2.0", "conclusion": "", "conclusion_evidence_refs": [],
            "conclusion_claim": {}, "facts": [{
                "statement": "总体良率为 91.2%。", "evidence_refs": ["TOOL:S09"],
            }], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }, untraced)
        fact = next(item for item in result.report.claim_support if item["category"] == "fact")
        self.assertEqual(fact["support"], "unsupported")
        self.assertIn("没有可追溯的证据检查", "".join(fact["reasons"]))

    def _empty_result_contract(self):
        contract, _ = _supported_yield_contract()
        semantics = {
            "TOOL:S05": {
                "kind": "event", "semantic_id": "process_excursion", "grain": "event",
                "scope": {"fab_ids": ("FAB",)}, "start": "2026-06-21", "end": "2026-07-18",
                "filter_provenance": "fixed_report", "scope_role": "primary",
            },
        }
        evidence = {"TOOL:S05": {
            "statuses": {"YLD-03": "partial"}, "risk_codes": (),
            "critical_risk_codes": ("empty_result",), "conflict_codes": (),
        }}
        return replace(
            contract, permitted_source_refs=("TOOL:S05",), source_semantics=semantics,
            source_scope_roles={"TOOL:S05": "primary"}, reference_evidence=evidence,
        )

    def test_v2_absence_fact_from_empty_result_is_limited_not_rejected(self):
        contract = self._empty_result_contract()
        for statement in (
            "最近四周内未检索到任何工艺异常事件。",
            "同期该设备未返回任何过程异常事件记录。",
        ):
            with self.subTest(statement=statement):
                result = synthesize_submission({
                    "analysis_protocol_version": "2.0", "conclusion": statement,
                    "conclusion_evidence_refs": [], "conclusion_claim": {"inference_indices": []},
                    "facts": [{"statement": statement, "evidence_refs": ["TOOL:S05"]}],
                    "inferences": [], "hypotheses": [], "recommendations": [],
                    "limitations": [], "source_refs": [],
                }, contract)

                fact = next(item for item in result.report.claim_support if item["category"] == "fact")
                self.assertEqual(fact["support"], "limited")
                self.assertIn("**事实**", result.answer)
                self.assertIn(statement, result.answer)
                self.assertIn("空结果仅表示该查询范围内未检索到记录", result.answer)

        positive = synthesize_submission({
            "analysis_protocol_version": "2.0", "conclusion": "",
            "conclusion_evidence_refs": [], "conclusion_claim": {},
            "facts": [{
                "statement": "同期发生 3 次工艺异常事件。", "evidence_refs": ["TOOL:S05"],
            }], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }, contract)
        fact = next(item for item in positive.report.claim_support if item["category"] == "fact")
        self.assertEqual(fact["support"], "unsupported")
        self.assertIn("empty_result", "".join(fact["reasons"]))

        # A limited fact caused by truncation must not be disclosed as an empty
        # result, even when its wording happens to be an absence statement.
        warned_contract = replace(contract, reference_evidence={
            "TOOL:S05": {
                "statuses": {"YLD-03": "covered"}, "risk_codes": ("result_truncated",),
                "critical_risk_codes": (), "conflict_codes": (),
            },
        })
        warned = synthesize_submission({
            "analysis_protocol_version": "2.0", "conclusion": "",
            "conclusion_evidence_refs": [], "conclusion_claim": {},
            "facts": [{
                "statement": "最近四周内未检索到任何工艺异常事件。",
                "evidence_refs": ["TOOL:S05"],
            }], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }, warned_contract)
        fact = next(item for item in warned.report.claim_support if item["category"] == "fact")
        self.assertEqual(fact["support"], "limited")
        self.assertNotIn("空结果仅表示", warned.answer)

    def test_adopted_conclusion_is_labelled_when_hedged_or_limited(self):
        contract, _ = _supported_yield_contract()
        reference = next(
            ref for ref, item in (contract.reference_evidence or {}).items()
            if ref.startswith("TOOL:S") and not item.get("critical_risk_codes")
        )
        hedged = synthesize_submission({
            "conclusion": "可能仍需检查设备稳定性。",
            "conclusion_evidence_refs": [reference],
            "conclusion_claim": _structured_claim(contract, reference, "可能仍需检查设备稳定性。"),
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }, contract)
        self.assertIn("推测（未经证实）：", hedged.answer)

        limited_contract = replace(contract, reference_evidence={
            **contract.reference_evidence,
            reference: {**contract.reference_evidence[reference], "risk_codes": ("small_sample",)},
        })
        limited = synthesize_submission({
            "conclusion": "设备稳定性需要进一步检查。",
            "conclusion_evidence_refs": [reference],
            "conclusion_claim": _structured_claim(contract, reference, "设备稳定性需要进一步检查。"),
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }, limited_contract)
        self.assertIn("证据有限：", limited.answer)

    def test_clause_level_causal_assessment_preserves_caution_and_rejects_assertions(self):
        contract, _ = _supported_yield_contract()
        contract = replace(contract, causal_claims_allowed=False)
        reference = "TOOL:S01"

        for statement in (
            "当前数据不能证明设备漂移导致良率下降。",
            "是否由设备漂移导致良率下降仍需验证？",
            "设备漂移可能导致良率下降，仍需受控对照。",
        ):
            payload = {
                "conclusion": statement, "conclusion_evidence_refs": [reference],
                "conclusion_claim": _structured_claim(contract, reference, statement),
                "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
                "limitations": [], "source_refs": [],
            }
            result = synthesize_submission(payload, contract)
            conclusion = next(item for item in result.report.claim_support if item["category"] == "conclusion")
            self.assertEqual(conclusion["support"], "supported", statement)
            self.assertIn(statement, result.answer)

        for statement in (
            "设备漂移是良率下降的根因。",
            "问题出在设备漂移。",
            "良率下降由设备漂移引起。",
            "良率下降源于设备漂移。",
            "当前数据不能证明设备漂移导致良率下降。但是问题出在设备漂移。",
            "不能证明设备漂移导致良率下降，设备漂移造成良率下降。",
            "是否由设备漂移导致良率下降，设备漂移是根因。",
        ):
            payload = {
                "conclusion": statement, "conclusion_evidence_refs": [reference],
                "conclusion_claim": _structured_claim(contract, reference, statement),
                "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
                "limitations": [], "source_refs": [],
            }
            result = synthesize_submission(payload, contract)
            conclusion = next(item for item in result.report.claim_support if item["category"] == "conclusion")
            self.assertEqual(conclusion["support"], "unsupported", statement)
            self.assertIn("当前证据未能验证模型提交的结论", result.answer)

        for statement in ("是否存在设备漂移？", "设备漂移可能是主因。"):
            fact_payload = {
                "conclusion": "当前记录需要复核。", "conclusion_evidence_refs": [reference],
                "conclusion_claim": _structured_claim(contract, reference, "当前记录需要复核。"),
                "facts": [_structured_claim(contract, reference, statement)],
                "inferences": [], "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
            }
            fact_result = synthesize_submission(fact_payload, contract)
            fact = next(item for item in fact_result.report.claim_support if item["category"] == "fact")
            self.assertEqual(fact["support"], "unsupported", statement)
            self.assertIn("直接事实不能使用", "".join(fact["reasons"]))

        definitive_contract = replace(contract, causal_claims_allowed=True)
        definitive_payload = {
            "conclusion": "可以确定主要原因是设备漂移。", "conclusion_evidence_refs": [reference],
            "conclusion_claim": _structured_claim(definitive_contract, reference, "可以确定主要原因是设备漂移。"),
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        definitive_result = synthesize_submission(definitive_payload, definitive_contract)
        definitive = next(item for item in definitive_result.report.claim_support if item["category"] == "conclusion")
        self.assertEqual(definitive["support"], "unsupported")

        trend_reference = "TOOL:S02"
        observed_payload = {
            "conclusion": "当前趋势数据已经证实良率下降。", "conclusion_evidence_refs": [trend_reference],
            "conclusion_claim": _structured_claim(definitive_contract, trend_reference, "当前趋势数据已经证实良率下降。"),
            "facts": [_structured_claim(definitive_contract, trend_reference, "当前趋势数据已经证实良率下降。")],
            "inferences": [], "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
        }
        observed_result = synthesize_submission(observed_payload, definitive_contract)
        observed_support = {
            item["category"]: item["support"] for item in observed_result.report.claim_support
            if item["category"] in {"conclusion", "fact"}
        }
        self.assertEqual(observed_support, {"conclusion": "supported", "fact": "supported"})

        diagnosis_payload = {
            "conclusion": "当前数据已经证实设备漂移是根因。", "conclusion_evidence_refs": [reference],
            "conclusion_claim": _structured_claim(definitive_contract, reference, "当前数据已经证实设备漂移是根因。"),
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        diagnosis_result = synthesize_submission(diagnosis_payload, definitive_contract)
        diagnosis = next(item for item in diagnosis_result.report.claim_support if item["category"] == "conclusion")
        self.assertEqual(diagnosis["support"], "unsupported")

    def test_v2_hypothetical_causal_inference_is_demoted_and_model_mechanism_is_retained(self):
        contract, _ = _supported_yield_contract()
        scope = {"equipment_ids": ("EQ-1",)}
        semantics = {
            ref: {
                "kind": "metric", "semantic_id": semantic, "grain": "equipment_signal",
                "scope": scope, "start": "2026-07-01", "end": "2026-07-07",
                "filter_provenance": "fixed_report", "scope_role": "primary",
            }
            for ref, semantic in (
                ("TOOL:S01", "equipment_alarm_count"),
                ("TOOL:S02", "equipment_throughput"),
            )
        }
        contract = replace(
            contract, causal_claims_allowed=False, primary_scope_type="equipment",
            primary_scope_labels=("EQ-1",), permitted_source_refs=tuple(semantics),
            source_semantics=semantics, source_scope_roles={ref: "primary" for ref in semantics},
            reference_evidence={
                ref: {"statuses": {"E-1": "covered"}, "risk_codes": (), "critical_risk_codes": (), "conflict_codes": ()}
                for ref in semantics
            },
        )
        fact = lambda statement, ref, semantic: {
            "statement": statement, "evidence_refs": [ref], "semantic_id": semantic,
            "scope": scope, "time_range": {"start": "2026-07-01", "end": "2026-07-07"}, "claim_role": "primary",
        }
        payload = {
            "analysis_protocol_version": "2.0", "conclusion": "是否由告警增加导致吞吐下降仍需验证？",
            "conclusion_evidence_refs": [], "conclusion_claim": {
                "inference_indices": [0], "scope": scope,
                "time_range": {"start": "2026-07-01", "end": "2026-07-07"}, "claim_role": "primary",
            },
            "facts": [
                fact("告警增加。", "TOOL:S01", "equipment_alarm_count"),
                fact("吞吐下降。", "TOOL:S02", "equipment_throughput"),
            ],
            "inferences": [{
                "statement": "是否由告警增加导致吞吐下降仍需验证？", "fact_indices": [0, 1],
                "basis": "两项观测在同一设备和时间窗内出现。", "uncertainty": "尚未进行受控对照。",
                "scope": scope, "time_range": {"start": "2026-07-01", "end": "2026-07-07"}, "claim_role": "primary",
            }],
            "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, contract)
        inference = next(item for item in result.report.claim_support if item["category"] == "inference")
        conclusion = next(item for item in result.report.claim_support if item["category"] == "conclusion")
        self.assertEqual(inference["support"], "unsupported")
        self.assertIn("待验证内容", "".join(inference["reasons"]))
        self.assertEqual(conclusion["support"], "unsupported")

        selection, plan = _context("查询 GaN 与 Si 器件工艺差异 SOP")
        knowledge_contract = create_answer_contract(
            validate_evidence(plan, selection.selected_playbook, []), allow_model_knowledge_fallback=True,
        )
        for generic_statement in ("通常，温度升高会导致扩散速度增加。", "通常温度变化会导致晶圆应力增加。"):
            knowledge_payload = {
                "conclusion": "以下为一般技术机理说明。", "conclusion_evidence_refs": [MODEL_KNOWLEDGE_REF],
                "facts": [], "inferences": [{
                    "statement": generic_statement, "evidence_refs": [MODEL_KNOWLEDGE_REF],
                }],
                "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [MODEL_KNOWLEDGE_REF],
            }
            knowledge_result = synthesize_submission(knowledge_payload, knowledge_contract)
            knowledge_inference = next(item for item in knowledge_result.report.claim_support if item["category"] == "inference")
            self.assertEqual(knowledge_inference["support"], "supported", generic_statement)
            self.assertIn(generic_statement, knowledge_result.answer)

        production_payload = {
            **knowledge_payload,
            "inferences": [{
                "statement": "一般而言，当前 CMP-03 漂移导致良率下降。",
                "evidence_refs": [MODEL_KNOWLEDGE_REF],
            }],
        }
        production_result = synthesize_submission(production_payload, knowledge_contract)
        production = next(item for item in production_result.report.claim_support if item["category"] == "inference")
        self.assertEqual(production["support"], "unsupported")
        self.assertIn("**待验证内容**", production_result.answer)
        self.assertIn("一般而言，当前 CMP-03 漂移导致良率下降。 [模型通用知识]", production_result.answer)
        self.assertNotIn("模型通用知识：一般而言，当前 CMP-03 漂移导致良率下降。", production_result.answer)

    def test_presentation_selection_obeys_current_request(self):
        contract, _ = _supported_yield_contract()
        self.assertEqual(replace(contract, presentation="brief").presentation, "brief")
        self.assertEqual(_select_presentation("与前天比较，用表格"), "table")
        self.assertEqual(_select_presentation("一句话总结良率"), "brief")
        self.assertEqual(_select_presentation("输出完整诊断报告"), "report")
        self.assertEqual(_select_presentation("一句话总结", "请用表格比较"), "brief")
        self.assertEqual(_select_presentation("继续分析", "请用表格比较"), "table")

    def test_metric_question_without_explicit_format_stays_structured(self):
        """A bare metric question must keep evidence sections, not collapse to brief."""
        self.assertEqual(_select_presentation("光刻机台的良率情况"), "compact")
        self.assertEqual(_select_presentation("今天良率多少"), "compact")
        self.assertEqual(_select_presentation("Cpk 怎么样"), "compact")

    def test_brief_keeps_one_paragraph_per_category(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "当前证据支持方向性判断。",
            "conclusion_evidence_refs": ["TOOL:get_fab_overview"],
            "facts": [
                {"statement": "第一条证据。", "evidence_refs": ["TOOL:get_fab_overview"]},
                {"statement": "第二条证据。", "evidence_refs": ["TOOL:get_yield_trend"]},
            ],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": ["比较范围需要进一步复核。"], "source_refs": ["KB-1"],
        }
        brief = synthesize_submission(payload, replace(contract, presentation="brief"), sources)
        self.assertIn("\n\n", brief.answer)
        self.assertGreater(len(brief.answer.splitlines()), 1)

    def test_brief_and_table_keep_evidence_limits(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "当前证据支持方向性判断。",
            "conclusion_evidence_refs": ["TOOL:get_fab_overview"],
            "facts": [
                {"statement": "第一条证据。", "evidence_refs": ["TOOL:get_fab_overview"]},
                {"statement": "第二条证据。", "evidence_refs": ["TOOL:get_yield_trend"]},
            ],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": ["比较范围需要进一步复核。"], "source_refs": ["KB-1"],
        }
        brief = synthesize_submission(payload, replace(contract, presentation="brief"), sources)
        table = synthesize_submission(payload, replace(contract, presentation="table"), sources)
        self.assertIn("证据限制：", brief.answer)
        self.assertIn("比较范围需要进一步复核", brief.answer)
        self.assertIn("第一条证据", brief.answer)
        self.assertIn("第二条证据", brief.answer)
        self.assertIn("| 类型 | 内容 |", table.answer)
        self.assertEqual(brief.report.source_refs, table.report.source_refs)

    def test_brief_caps_items_and_limitations(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "整体良率约 92%。",
            "conclusion_evidence_refs": [],
            "facts": [
                {"statement": f"条目{index}。", "evidence_refs": []}
                for index in range(6)
            ],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [f"限制{index}。" for index in range(9)],
            "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="brief"), sources)
        self.assertIn("条目0", result.answer)
        self.assertIn("条目1", result.answer)
        self.assertNotIn("条目2", result.answer)
        self.assertIn("限制0", result.answer)
        self.assertIn("限制2", result.answer)
        self.assertNotIn("限制3", result.answer)
        self.assertLess(len(result.answer), 900)

    def test_brief_prompt_states_the_short_budget(self):
        contract, _ = _supported_yield_contract()
        message = synthesizer_system_message(replace(contract, presentation="brief"))
        self.assertIn("presentation=brief", message)
        self.assertIn("最多 2 条", message)
    def test_submit_schema_exposes_presentation_enum(self):
        props = SUBMIT_ANALYSIS_TOOL["function"]["parameters"]["properties"]
        self.assertEqual(props["presentation"]["enum"], ["brief", "compact", "report", "table"])
        self.assertNotIn("presentation", SUBMIT_ANALYSIS_TOOL["function"]["parameters"]["required"])

    def test_model_presentation_is_honoured_and_budgeted(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "presentation": "table",
            "conclusion": "当前证据支持方向性判断。",
            "conclusion_evidence_refs": [],
            "facts": [
                {"statement": f"条目{index}。", "evidence_refs": []} for index in range(12)
            ],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="brief"), sources)
        self.assertEqual(result.report.presentation, "table")
        self.assertEqual(result.report.presentation_source, "model")

    def test_invalid_presentation_falls_back_to_contract(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "presentation": "novel",
            "conclusion": "结论", "conclusion_evidence_refs": [],
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        self.assertEqual(result.report.presentation, "compact")
        self.assertEqual(result.report.presentation_source, "fallback")

    def test_rule_mode_ignores_the_model_choice(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "presentation": "report",
            "conclusion": "结论", "conclusion_evidence_refs": [],
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        with patch.dict("os.environ", {"FAB_PRESENTATION_MODE": "rule"}):
            result = synthesize_submission(payload, replace(contract, presentation="brief"), sources)
        self.assertEqual(result.report.presentation, "brief")
        self.assertEqual(result.report.presentation_source, "rule")

    def test_compact_budget_drops_excess_claims_and_reports_it(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "结论", "conclusion_evidence_refs": [],
            "facts": [
                {"statement": f"条目{index}。", "evidence_refs": []} for index in range(12)
            ],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        self.assertIn("已省略", result.answer)
        self.assertLessEqual(result.answer.count("条目"), 8)

    def test_presentation_guidance_is_appended_last(self):
        contract, _ = _supported_yield_contract()
        message = synthesizer_system_message(contract)
        self.assertLess(message.index("presentation 字段"), message.index("answer_contract="))
    def test_fact_metadata_is_derived_from_evidence(self):
        contract, sources = _supported_yield_contract()
        reference = next(ref for ref in contract.permitted_source_refs if ref.startswith("TOOL:S"))
        payload = {
            "analysis_protocol_version": "2.0",
            "conclusion": "整体良率约为 91.2%。",
            "conclusion_evidence_refs": [reference],
            "facts": [{"statement": "整体良率为 91.2%。", "evidence_refs": [reference]}],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        fact_support = [item for item in result.report.claim_support if item["category"] == "fact"]
        self.assertTrue(fact_support)
        self.assertEqual(fact_support[0]["support"], "supported")
        self.assertIn("**事实**", result.answer)

    def test_fact_scope_contradiction_stays_unsupported(self):
        contract, sources = _supported_yield_contract()
        reference = next(ref for ref in contract.permitted_source_refs if ref.startswith("TOOL:S"))
        payload = {
            "analysis_protocol_version": "2.0",
            "conclusion": "整体良率约为 91.2%。",
            "conclusion_evidence_refs": [reference],
            "facts": [{
                "statement": "ETCH-04 的良率为 91.2%。",
                "evidence_refs": [reference],
                "scope": {"equipment_ids": ["ETCH-04"]},
            }],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        fact_support = [item for item in result.report.claim_support if item["category"] == "fact"]
        self.assertTrue(fact_support)
        self.assertNotEqual(fact_support[0]["support"], "supported")

    def test_fact_schema_only_requires_statement_and_refs(self):
        facts = SUBMIT_ANALYSIS_TOOL["function"]["parameters"]["properties"]["facts"]
        self.assertEqual(facts["items"]["required"], ["statement", "evidence_refs"])
    def _v2_inference_payload(self, contract):
        references = [ref for ref in contract.permitted_source_refs if ref.startswith("TOOL:S")][:2]
        return references, {
            "analysis_protocol_version": "2.0",
            "conclusion": "当前缺陷构成与设备异常存在相关性，设备级根因仍需分层证据确认。",
            "conclusion_evidence_refs": [],
            "facts": [
                {"statement": "整体良率为 91.2%。", "evidence_refs": [references[0]]},
                {"statement": "Particle 缺陷占比 24%。", "evidence_refs": [references[1]]},
            ],
            "inferences": [{
                "statement": "缺陷构成与设备异常在同一范围和时间内同时出现，两者存在相关性。",
                "fact_indices": [0, 1],
                "basis": "两条事实的范围与时间一致。",
                "uncertainty": "缺少设备级缺陷占比。",
            }],
            "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
            "conclusion_claim": {"inference_indices": [0]},
        }

    def test_inference_metadata_is_derived_from_its_facts(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        inferences = [item for item in result.report.claim_support if item["category"] == "inference"]
        self.assertTrue(inferences)
        self.assertIn(inferences[0]["support"], {"supported", "limited"})
        self.assertNotIn("必须声明目标 scope", "".join(inferences[0]["reasons"]))

    def test_inference_with_contradictory_scope_stays_unsupported(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["inferences"][0]["scope"] = {"equipment_ids": ["ETCH-04"]}
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        inferences = [item for item in result.report.claim_support if item["category"] == "inference"]
        self.assertTrue(inferences)
        self.assertEqual(inferences[0]["support"], "unsupported")

    def test_conclusion_metadata_is_derived_from_verified_inferences(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        conclusions = [item for item in result.report.claim_support if item["category"] == "conclusion"]
        self.assertTrue(conclusions)
        self.assertIn(conclusions[0]["support"], {"supported", "limited"})
        self.assertNotIn("当前证据未能验证模型提交的结论。", result.answer)

    def test_conclusion_without_valid_inference_stays_unsupported(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["conclusion_claim"] = {"inference_indices": [5]}
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        conclusions = [item for item in result.report.claim_support if item["category"] == "conclusion"]
        self.assertEqual(conclusions[0]["support"], "unsupported")
    def test_fact_kind_contradiction_stays_unsupported(self):
        contract, sources = _supported_yield_contract()
        reference = next(ref for ref in contract.permitted_source_refs if ref.startswith("TOOL:S"))
        payload = {
            "analysis_protocol_version": "2.0",
            "conclusion": "整体良率约为 91.2%。",
            "conclusion_evidence_refs": [],
            "facts": [{
                "statement": "整体良率为 91.2%。",
                "evidence_refs": [reference],
                "claim_kind": "event",
            }],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        facts = [item for item in result.report.claim_support if item["category"] == "fact"]
        self.assertEqual(facts[0]["support"], "unsupported")
        self.assertIn("矛盾", "".join(facts[0]["reasons"]))

    def test_conclusion_scope_contradiction_stays_unsupported(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["conclusion_claim"] = {
            "inference_indices": [0],
            "scope": {"equipment_ids": ["ETCH-04"]},
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        conclusions = [item for item in result.report.claim_support if item["category"] == "conclusion"]
        self.assertEqual(conclusions[0]["support"], "unsupported")
    def test_knowledge_fact_ignores_a_time_range_the_source_lacks(self):
        contract, sources = _supported_yield_contract()
        reference = next(
            ref for ref, meta in contract.source_semantics.items() if meta["kind"] == "document"
        )
        payload = {
            "analysis_protocol_version": "2.0",
            "conclusion": "知识库给出良率分析的常见方向。",
            "conclusion_evidence_refs": [],
            "facts": [{
                "statement": "知识库提示良率分析应先分层到产品和制程。",
                "evidence_refs": [reference],
                "time_range": {"start": "2026-06-21", "end": "2026-07-18"},
            }],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        facts = [item for item in result.report.claim_support if item["category"] == "fact"]
        self.assertTrue(facts)
        self.assertEqual(facts[0]["support"], "supported")
    def test_single_fact_inference_is_limited_and_reaches_the_conclusion(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["inferences"][0]["fact_indices"] = [0]
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        inferences = [item for item in result.report.claim_support if item["category"] == "inference"]
        self.assertEqual(inferences[0]["support"], "limited")
        self.assertIn("单条事实", "".join(inferences[0]["reasons"]))
        conclusions = [item for item in result.report.claim_support if item["category"] == "conclusion"]
        self.assertIn(conclusions[0]["support"], {"limited", "supported"})
        self.assertNotIn("当前证据未能验证模型提交的结论。", result.answer)

    def test_duplicate_fact_indices_stay_unsupported(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["inferences"][0]["fact_indices"] = [0, 0]
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        inferences = [item for item in result.report.claim_support if item["category"] == "inference"]
        self.assertEqual(inferences[0]["support"], "unsupported")

    def test_empty_fact_indices_stay_unsupported(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["inferences"][0]["fact_indices"] = []
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        inferences = [item for item in result.report.claim_support if item["category"] == "inference"]
        self.assertEqual(inferences[0]["support"], "unsupported")
    def test_conclusion_uses_the_verified_subset_when_some_references_fail(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["inferences"][0]["fact_indices"] = [0]
        payload["inferences"].append({
            "statement": "第二条推断依赖重复事实。",
            "fact_indices": [0, 0],
            "basis": "依据。",
            "uncertainty": "不确定性。",
        })
        payload["conclusion_claim"] = {"inference_indices": [0, 1]}
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        conclusions = [item for item in result.report.claim_support if item["category"] == "conclusion"]
        self.assertIn(conclusions[0]["support"], {"limited", "supported"})
        self.assertNotIn("当前证据未能验证模型提交的结论。", result.answer)
        self.assertIn("未通过校验的推断", result.answer)

    def test_conclusion_with_only_rejected_inferences_is_replaced_and_explained(self):
        contract, sources = _supported_yield_contract()
        _, payload = self._v2_inference_payload(contract)
        payload["inferences"][0]["fact_indices"] = [0, 0]
        payload["conclusion_claim"] = {"inference_indices": [0]}
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        conclusions = [item for item in result.report.claim_support if item["category"] == "conclusion"]
        self.assertEqual(conclusions[0]["support"], "unsupported")
        self.assertIn("当前证据未能验证模型提交的结论。", result.answer)
        self.assertIn("结论未被采纳", result.answer)
    def test_compact_renders_one_bullet_per_item(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "当前证据支持方向性判断。",
            "conclusion_evidence_refs": ["TOOL:get_fab_overview"],
            "facts": [
                {"statement": "第一条证据。", "evidence_refs": ["TOOL:get_fab_overview"]},
                {"statement": "第二条证据。", "evidence_refs": ["TOOL:get_yield_trend"]},
            ],
            "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": ["比较范围需要进一步复核。"], "source_refs": ["KB-1"],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        self.assertIn("**结论**", result.answer)
        self.assertTrue(any(f"**{title}**" in result.answer for title in ("事实", "待验证")))
        self.assertIn("\n- 第一条证据", result.answer)
        self.assertIn("\n- 第二条证据", result.answer)
        # Long lists must not collapse into one semicolon-joined paragraph.
        self.assertNotIn("；第二条证据", result.answer)
    def test_compact_has_no_empty_placeholders_or_report_headings(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "当前证据支持方向性判断。", "conclusion_evidence_refs": [],
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="compact"), sources)
        self.assertNotIn("## ", result.answer)
        self.assertNotIn("未识别到额外证据限制", result.answer)
        self.assertIn("结论", result.report.sections)

    def test_table_escapes_claim_content(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "A | B\n下一行", "conclusion_evidence_refs": [],
            "facts": [], "inferences": [], "hypotheses": [], "recommendations": [],
            "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="table"), sources)
        self.assertIn("A \\| B 下一行", result.answer)

    def test_model_knowledge_brief_and_table_keep_all_retained_content(self):
        selection, plan = _context("查询 GaN 与 Si 器件工艺差异 SOP")
        validation = validate_evidence(plan, selection.selected_playbook, [])
        contract = create_answer_contract(validation, allow_model_knowledge_fallback=True)
        payload = {
            "conclusion": "一般技术说明。", "conclusion_evidence_refs": [MODEL_KNOWLEDGE_REF],
            "facts": [],
            "inferences": [{"statement": "知识 | 内容", "evidence_refs": [MODEL_KNOWLEDGE_REF]}],
            "hypotheses": [{"statement": "待验证\n内容", "evidence_refs": ["BAD"], "verification": "复核"}],
            "recommendations": [{"action": "采取复核", "rationale": "降低风险", "requires_review": False}],
            "limitations": [], "source_refs": [MODEL_KNOWLEDGE_REF],
        }
        brief = synthesize_submission(payload, replace(contract, presentation="brief"))
        table = synthesize_submission(payload, replace(contract, presentation="table"))
        for text in (brief.answer, table.answer):
            self.assertIn("知识", text)
            self.assertIn("待验证", text)
            self.assertIn("采取复核", text)
            self.assertIn(MODEL_KNOWLEDGE_DISCLOSURE, text)
        self.assertIn("知识 \\| 内容", table.answer)

    def test_not_applicable_ignores_presentation_without_regression(self):
        selection, plan = _context("你好")
        contract = create_answer_contract(validate_evidence(plan, selection.selected_playbook, []), question="请用表格")
        result = synthesize_submission({"conclusion": "普通回答"}, contract)
        self.assertEqual((result.answer, result.report.status, result.report.sections), ("普通回答", "not_applicable", ()))

    def test_manufacturing_claim_without_structured_contract_is_demoted_without_name_matching(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "当前局部指标需要优先处置。",
            "conclusion_evidence_refs": ["TOOL:get_fab_overview"],
            "facts": [{"statement": "当前局部指标为 91.2%。", "evidence_refs": ["TOOL:get_fab_overview"]}],
            "inferences": [], "hypotheses": [], "recommendations": [], "limitations": [], "source_refs": [],
        }
        result = synthesize_submission(payload, replace(contract, presentation="report"), sources)
        self.assertNotIn("## 已确认事实\n- 当前局部指标为 91.2%", result.answer)
        self.assertIn("当前证据未能验证模型提交的结论", result.answer)

    def test_structured_submission_omits_empty_sections_and_keeps_valid_sources(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "当前总体良率下降与 Nova-P1 产品内下降同时出现，但因果关系尚未证明。",
            "facts": [{
                "statement": "最近四周总体良率为 91.2%。",
                "evidence_refs": ["TOOL:get_fab_overview"],
            }],
            "inferences": [{
                "statement": "产品内变化比产品组合变化更值得优先检查。",
                "evidence_refs": ["TOOL:query_manufacturing_data"],
            }],
            "hypotheses": [{
                "statement": "Particle 缺陷可能与下降同期。",
                "evidence_refs": ["TOOL:get_defect_pareto", "KB-1"],
                "verification": "按产品和周次关联缺陷与良率。",
            }],
            "recommendations": [{
                "action": "复核 Nova-P1 同期缺陷批次。",
                "rationale": "产品分层显示该产品需要优先检查。",
                "requires_review": False,
            }],
            "limitations": ["当前分析未证明制程缺陷与良率下降存在因果关系。"],
            "source_refs": ["KB-1"],
        }

        result = synthesize_submission(payload, replace(contract, presentation="report"), sources)

        self.assertIn("## 结论", result.answer)
        self.assertIn("## 待验证假设", result.answer)
        self.assertIn("## 建议", result.answer)
        self.assertNotIn("当前没有", result.answer)
        self.assertIn("[数据 get_fab_overview]", result.answer)
        self.assertIn("[来源 KB-1]", result.answer)
        self.assertNotIn("## 来源", result.answer)
        self.assertEqual(result.report.status, "structured")
        self.assertEqual(result.report.invalid_source_refs, ())
        self.assertGreaterEqual(result.report.moved_claims, 0)

    def test_insufficient_evidence_demotes_conclusion_and_unreferenced_facts(self):
        selection, plan = _context("分析 CMP-03 最近7天 Cpk 不合格")
        validation = validate_evidence(plan, selection.selected_playbook, [])
        contract = create_answer_contract(validation)
        payload = {
            "conclusion": "可以确定主要原因是 CMP-03 抛光头老化。",
            "facts": [{"statement": "CMP-03 已经导致全部批次异常。", "evidence_refs": []}],
            "inferences": [],
            "hypotheses": [],
            "recommendations": [],
            "limitations": [],
            "source_refs": [],
        }

        result = synthesize_submission(payload, contract)

        self.assertIn("当前证据未能验证模型提交的结论", result.answer)
        self.assertNotIn("可以确定主要原因是 CMP-03 抛光头老化", result.answer)
        self.assertNotIn("CMP-03 已经导致全部批次异常", result.answer)
        self.assertNotIn("## 已确认事实\n- CMP-03", result.answer)
        self.assertGreaterEqual(result.report.moved_claims, 1)
        self.assertTrue(result.report.wording_adjustments)

    def test_empty_knowledge_search_allows_disclosed_model_knowledge(self):
        selection, plan = _context("查询 GaN 与 Si 器件工艺差异 SOP")
        empty_search = _observation(plan, "search_knowledge", [])
        validation = validate_evidence(plan, selection.selected_playbook, [empty_search])
        contract = create_answer_contract(
            validation,
            allow_model_knowledge_fallback=True,
        )
        payload = {
            "conclusion": "GaN 与 Si 器件的主要差异来自材料特性和器件结构。",
            "facts": [],
            "inferences": [{
                "statement": "GaN 的宽禁带和高击穿场强通常更适合高压、高频功率器件。",
                "evidence_refs": [MODEL_KNOWLEDGE_REF],
            }],
            "hypotheses": [],
            "recommendations": [],
            "limitations": [],
            "source_refs": [MODEL_KNOWLEDGE_REF],
        }

        result = synthesize_submission(payload, contract)

        self.assertTrue(contract.model_knowledge_fallback)
        self.assertIn(MODEL_KNOWLEDGE_DISCLOSURE, result.answer)
        self.assertIn("GaN 的宽禁带", result.answer)
        self.assertIn("**模型通用知识**", result.answer)
        self.assertIn("[模型通用知识]", result.answer)
        self.assertNotIn("## 来源", result.answer)
        self.assertNotIn("不能形成诊断性结论", result.answer)
        self.assertNotIn("缺少字段", result.answer)

    def test_model_knowledge_fact_is_audited_as_downgraded_inference(self):
        selection, plan = _context("查询 GaN 与 Si 器件工艺差异 SOP")
        contract = create_answer_contract(
            validate_evidence(plan, selection.selected_playbook, []),
            allow_model_knowledge_fallback=True,
        )
        payload = {
            "conclusion": "一般技术说明。", "conclusion_evidence_refs": [MODEL_KNOWLEDGE_REF],
            "facts": [{"statement": "GaN 通常适合高压应用。", "evidence_refs": []}],
            "inferences": [], "hypotheses": [], "recommendations": [], "limitations": [],
            "source_refs": [MODEL_KNOWLEDGE_REF],
        }

        result = synthesize_submission(payload, contract)

        fact = next(item for item in result.report.claim_support if item["category"] == "fact")
        self.assertEqual(fact["support"], "unsupported")
        self.assertIn("不能确认厂内事实", "".join(fact["reasons"]))
        self.assertIn("GaN 通常适合高压应用", result.answer)
        self.assertIn("[模型通用知识]", result.answer)

    def test_invalid_source_is_removed_and_reported(self):
        contract, sources = _supported_yield_contract()
        payload = {
            "conclusion": "当前证据支持方向性判断。",
            "facts": [{
                "statement": "总体良率为 91.2%。 [来源 KB-FAKE]",
                "evidence_refs": ["TOOL:get_fab_overview"],
            }],
            "inferences": [],
            "hypotheses": [],
            "recommendations": [],
            "limitations": [],
            "source_refs": ["KB-FAKE"],
        }

        result = synthesize_submission(payload, contract, sources)

        self.assertNotIn("[来源 KB-FAKE]", result.answer)
        self.assertEqual(result.report.invalid_source_refs, ("KB-FAKE",))

    def test_process_claim_cannot_use_fab_context_as_primary_scope_evidence(self):
        selection, plan = _context("分析最近一周刻蚀机台状况")
        observations = [
            EvidenceObservation(
                step.tool,
                step.parameters,
                "success",
                agent_module.TOOL_HANDLERS[step.tool](**step.parameters),
            )
            for step in plan.steps
        ]
        validation = validate_evidence(plan, selection.selected_playbook, observations)
        contract = create_answer_contract(validation)
        payload = {
            "conclusion": "刻蚀良率为 90%。",
            "conclusion_evidence_refs": ["TOOL:get_fab_overview"],
            "facts": [
                {
                    "statement": "刻蚀良率为 90%。",
                    "evidence_refs": ["TOOL:get_fab_overview"],
                },
                {
                    "statement": "整厂良率为 90%。",
                    "evidence_refs": ["TOOL:get_fab_overview"],
                },
            ],
            "inferences": [],
            "hypotheses": [],
            "recommendations": [],
            "limitations": [],
            "source_refs": [],
        }

        result = synthesize_submission(payload, contract)

        self.assertIn("当前证据未能验证模型提交的结论", result.answer)
        self.assertNotIn("## 已确认事实\n- 整厂良率为 90%", result.answer)
        self.assertNotIn("## 已确认事实\n- 刻蚀良率为 90%", result.answer)
        self.assertIn("范围证据不匹配", " ".join(result.report.wording_adjustments))

    def test_legacy_answer_is_repaired_only_for_domain_plan(self):
        contract, sources = _supported_yield_contract()
        repaired = synthesize_legacy_answer("模型返回了未分段答案。", contract, sources)

        self.assertEqual(repaired.report.status, "repaired")
        self.assertIn("证据限制：", repaired.answer)

        selection, plan = _context("你好")
        validation = validate_evidence(plan, selection.selected_playbook, [])
        generic = synthesize_legacy_answer("保持原样", create_answer_contract(validation))
        self.assertEqual(generic.answer, "保持原样")
        self.assertEqual(generic.report.status, "not_applicable")

    def test_agent_accepts_submit_analysis_and_streams_rendered_answer(self):
        requests: list[dict] = []
        events: list[dict] = []

        async def fake_stream(client, endpoint, headers, request_payload, progress, stream_state):
            requests.append(request_payload)
            contract_message = next(
                item["content"] for item in request_payload["messages"]
                if item["role"] == "system" and "answer_contract=" in item["content"]
            )
            contract = json.loads(contract_message.split("answer_contract=", 1)[1])
            reference = next(item for item in contract["permitted_source_refs"] if item.startswith("TOOL:S"))
            semantic = contract["source_semantics"][reference]
            claim = {
                "claim_kind": semantic["kind"],
                "semantic_id": semantic["semantic_id"],
                "scope": semantic["scope"],
                "grain": semantic["grain"],
                "time_range": (
                    {"start": semantic["start"], "end": semantic["end"]}
                    if semantic["start"] or semantic["end"] else {}
                ),
                "claim_role": semantic["scope_role"],
            }
            submission = {
                "conclusion": "CMP-03 的能力偏低，但当前只能形成待验证假设。",
                "conclusion_evidence_refs": [reference],
                "conclusion_claim": claim,
                "facts": [{
                    "statement": "CMP-03 Cpk 为 1.1。",
                    "evidence_refs": [reference],
                    **claim,
                }],
                "inferences": [],
                "hypotheses": [],
                "recommendations": [],
                "limitations": [],
                "source_refs": [reference],
            }
            return ({
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "submit-call",
                    "type": "function",
                    "function": {"name": "submit_analysis", "arguments": json.dumps(submission)},
                }],
            }, {"total_tokens": 8}, "response-1")

        async def progress(event: dict) -> None:
            events.append(event)

        settings = SimpleNamespace(
            model_connection=SimpleNamespace(provider="test", api_key="test-key", base_url="https://example.test", model="test-model"),
            api_timeout_seconds=5,
            model_max_retries=0,
            model_retry_base_seconds=0.05,
        )
        rows = [{
            "equipment_id": "CMP-03", "samples": 120, "mean_value": 100.0, "sigma": 1.0,
            "cpk": 1.1, "metric_name": "Thickness", "metric_unit": "nm",
            "spec_lsl": 95.0, "spec_usl": 105.0,
        }]
        with (
            patch("app.agent_runtime.service.get_settings", return_value=settings),
            patch("app.agent_runtime.service._stream_completion", new=fake_stream),
            patch.dict(agent_module.TOOL_HANDLERS, {
                "get_process_capability": lambda **_: rows,
                "get_recent_excursions": lambda **_: [],
                "get_sensor_summary": lambda **_: [],
                "search_knowledge": lambda **_: [],
            }),
        ):
            result = asyncio.run(agent_module._run_agent_impl(
                "分析 CMP-03 最近7天 Cpk 不合格", [], "run-answer-synthesizer-test", progress,
            ))

        streamed = "".join(event.get("delta", "") for event in events if event.get("event") == "answer_delta")
        self.assertEqual(streamed, result["answer"])
        self.assertEqual(result["answer_synthesis"]["status"], "structured")
        self.assertIn("**证据限制**", result["answer"])
        conclusion = result["answer"].split("\n\n", 1)[0]
        self.assertEqual(conclusion, "**结论**\n推测（未经证实）：CMP-03 的能力偏低，但当前只能形成待验证假设。")
        self.assertIn("**事实**\n- CMP-03 Cpk 为 1.1。", result["answer"])
        self.assertIn("submit_analysis", {tool["function"]["name"] for tool in requests[0]["tools"]})
        prompt_contract = next(
            json.loads(item["content"].split("answer_contract=", 1)[1])
            for item in requests[0]["messages"]
            if item["role"] == "system" and "answer_contract=" in item["content"]
        )
        self.assertEqual(prompt_contract["presentation"], "compact")
        self.assertEqual(len(requests), 1)
        self.assertEqual(result["model_tool_selection_calls"], 0)

    def test_agent_attempts_at_most_one_synthesis_only_repair_for_incomplete_submission(self):
        requests: list[dict] = []
        events: list[dict] = []
        round_number = 0

        async def fake_stream(client, endpoint, headers, request_payload, progress, stream_state):
            nonlocal round_number
            round_number += 1
            requests.append(request_payload)
            arguments = (
                '{"conclusion":"被截断的结构化回答"'
                if round_number == 1 else "{}"
            )
            return ({
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": f"submit-{round_number}",
                    "type": "function",
                    "function": {"name": "submit_analysis", "arguments": arguments},
                }],
            }, {"total_tokens": 8}, f"response-{round_number}")

        async def progress(event: dict) -> None:
            events.append(event)

        settings = SimpleNamespace(
            model_connection=SimpleNamespace(provider="test", api_key="test-key", base_url="https://example.test", model="test-model"),
            api_timeout_seconds=5,
            model_max_retries=0,
            model_retry_base_seconds=0.05,
        )
        with (
            patch("app.agent_runtime.service.get_settings", return_value=settings),
            patch("app.agent_runtime.service._stream_completion", new=fake_stream),
        ):
            result = asyncio.run(agent_module._run_agent_impl(
                "分析 CMP-03 最近7天 Cpk 不合格", [], "run-submit-retry-test", progress,
            ))

        self.assertEqual(len(requests), 2)
        self.assertEqual(
            [tool["function"]["name"] for tool in requests[1]["tools"]],
            ["submit_analysis"],
        )
        self.assertEqual(result["answer_synthesis"]["status"], "structured")
        self.assertEqual(
            result["answer_synthesis"]["repair_events"][0]["outcome"],
            "model_correction_accepted",
        )
        self.assertEqual(result["model_tool_selection_calls"], 0)
        validation_index = next(
            index for index, event in enumerate(events)
            if event.get("stage") == "validation"
        )
        first_answer_index = next(
            index for index, event in enumerate(events)
            if event.get("event") == "answer_delta"
        )
        self.assertLess(validation_index, first_answer_index)
        self.assertEqual(
            "".join(event.get("delta", "") for event in events if event.get("event") == "answer_delta"),
            result["answer"],
        )

    def test_legacy_repair_preserves_display_blocks_without_confirming_them(self):
        contract, sources = _supported_yield_contract()
        legacy = (
            "第一段保留引用 [来源 TOOL:get_fab_overview]。\n\n"
            "- 列表项一\n- 列表项二\n\n"
            "| 指标 | 值 |\n| --- | --- |\n| 良率 | 90% |"
        )

        repaired = synthesize_legacy_answer(legacy, contract, sources)

        self.assertEqual(repaired.report.status, "repaired")
        self.assertIn("第一段保留引用", repaired.answer)
        self.assertIn("第一段保留引用 [来源 TOOL:get_fab_overview]。\n\n- 列表项一\n- 列表项二", repaired.answer)
        self.assertIn("| 指标 | 值 |\n| --- | --- |\n| 良率 | 90% |", repaired.answer)
        self.assertNotIn("## 已确认事实", repaired.answer)
        self.assertEqual(repaired.report.repair_events[0]["outcome"], "preserved_as_unverified_blocks")

    def test_legacy_invalid_reference_remains_auditable(self):
        contract, sources = _supported_yield_contract()
        repaired = synthesize_legacy_answer("结论 [来源 NOT-A-SOURCE]", contract, sources)

        self.assertIn("NOT-A-SOURCE", repaired.report.invalid_source_refs)
        self.assertNotIn("NOT-A-SOURCE", repaired.report.source_refs)
        self.assertIn("[无效来源：NOT-A-SOURCE]", repaired.answer)
        self.assertIn("证据限制：以下原文", repaired.answer)

    def test_model_knowledge_legacy_preserves_layout_and_discloses_before_body(self):
        selection, plan = _context("查询 GaN 与 Si 器件工艺差异 SOP")
        contract = create_answer_contract(
            validate_evidence(plan, selection.selected_playbook, []),
            allow_model_knowledge_fallback=True,
        )
        legacy = "一般材料说明。\n\n- 宽禁带\n- 高击穿场强\n\n| 属性 | 说明 |\n| --- | --- |\n| GaN | 高频 |"
        repaired = synthesize_legacy_answer(legacy, contract)

        self.assertTrue(repaired.answer.startswith(MODEL_KNOWLEDGE_DISCLOSURE))
        self.assertIn("- 宽禁带\n- 高击穿场强", repaired.answer)
        self.assertIn("| 属性 | 说明 |\n| --- | --- |\n| GaN | 高频 |", repaired.answer)
        self.assertNotIn("## 已确认事实", repaired.answer)

    def test_model_repair_metadata_is_ignored_and_missing_fields_are_audited(self):
        contract, sources = _supported_yield_contract()
        result = synthesize_submission({
            "conclusion": "未验证结论", "facts": [], "inferences": [],
            "recommendations": [], "limitations": [],
            "_repair_events": None,
        }, contract, sources)
        self.assertNotIn("hidden reasoning", str(result.report.to_dict()))
        self.assertIn("missing_structured_field", {item["reason"] for item in result.report.repair_events})
        invalid = synthesize_submission({
            "facts": [{"statement": "声明", "evidence_refs": ["SECRET-REF"]}],
            "inferences": [], "hypotheses": [], "recommendations": [], "limitations": [],
            "_repair_events": "hidden reasoning secret",
        }, contract, sources)
        self.assertIn("SECRET-REF", invalid.report.invalid_source_refs)
        self.assertNotIn("hidden reasoning", str(invalid.report.to_dict()))


if __name__ == "__main__":
    unittest.main()
