from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.agent_runtime import service as agent_module
from app.planning_runtime.playbooks import select_playbook
from app.evidence.validator import EvidenceObservation, validator_system_message
from app.bootstrap.evidence_assembly import validate_evidence
from app.intent_runtime.routing import route_question
from app.planning_runtime.service import create_execution_plan
from app.demo_data.database import initialize
from app.demo_data.gan_publish import publish


def _context(question: str):
    route = route_question(question, current_date=date(2026, 7, 18))
    selection = select_playbook(route)
    return selection, create_execution_plan(question, route, selection)


def _observation(plan, tool: str, result, *, occurrence: int = 0, arguments: dict | None = None):
    steps = [step for step in plan.steps if step.tool == tool]
    return EvidenceObservation(
        tool,
        dict(arguments if arguments is not None else steps[occurrence].parameters),
        "success",
        result,
    )


class EvidenceValidatorTests(unittest.TestCase):
    def test_fab_diagnostic_real_reports_cover_all_required_evidence(self):
        selection, plan = _context("关于最近14天的制造数据你有什么改进建议")
        wide_selection, wide_plan = _context("关于目前的制造数据你有什么改进建议")
        # The question is frozen in July. Supply matching history rather than
        # relying on whichever month a developer's local database now contains.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            publish(root, 14, date(2026, 7, 18))
            env = {f"FAB_{key}_DATABASE_PATH": str(root / filename) for key, filename in (
                ("MANUFACTURING", "manufacturing_operations.db"), ("EQUIPMENT", "equipment_engineering.db"),
                ("QUALITY", "yield_quality.db"), ("KNOWLEDGE", "process_knowledge.db"),
                ("AGENT", "ai_operations.db"), ("PERSONAL", "personal_knowledge.db"),
            )}
            with patch.dict(os.environ, {**env, "FAB_DATABASE_DIR": str(root), "FAB_RUNTIME_DATABASE_DIR": str(root),
                                         "FAB_DATABASE_PATH": str(root / "unused.db")}):
                initialize()
                def read_reports(request):
                    return [
                        EvidenceObservation(step.tool, step.parameters, "success",
                                            agent_module.TOOL_HANDLERS[step.tool](**step.parameters))
                        for step in request.steps
                    ]

                observations = read_reports(plan)
                wide_observations = read_reports(wide_plan)

        validation = validate_evidence(plan, selection.selected_playbook, observations)
        # The same 14-day history cannot prove a 90-day downtime or utilization.
        partial = validate_evidence(wide_plan, wide_selection.selected_playbook, wide_observations)
        self.assertEqual(partial.coverage["required_covered"], 3)
        for tool, field in (("get_equipment_health", "downtime_minutes"),
                            ("get_equipment_productivity", "productive_pct")):
            rows = next(item.result for item in wide_observations if item.tool == tool)
            self.assertTrue(rows)
            self.assertTrue(all(row[field] is None and row["state_coverage"] == "partial" for row in rows))
        capability_rows = next(
            item.result for item in observations if item.tool == "get_process_capability"
        )

        self.assertEqual(validation.coverage["required_total"], 4)
        self.assertEqual(validation.coverage["required_covered"], 4)
        self.assertEqual(validation.coverage["required_coverage_pct"], 100.0)
        self.assertEqual({item["process_step"] for item in capability_rows},
                         {"EPI","LITHO","ETCH","CLEAN","PVD","DIFFUSION","CVD","METROLOGY","CP"})
        self.assertEqual(validation.primary_scope_type, "fab")
        self.assertEqual(validation.source_scope_roles["TOOL:get_fab_overview"], "primary")

    def test_process_scope_marks_unfiltered_fab_tools_as_context_only(self):
        selection, plan = _context("分析最近一周刻蚀机台状况")
        validation = validate_evidence(plan, selection.selected_playbook, [])

        self.assertEqual(validation.primary_scope_type, "process")
        self.assertEqual(validation.primary_scope_ids, ("ETCH",))
        self.assertEqual(validation.source_scope_roles["TOOL:get_fab_overview"], "context_only")
        self.assertEqual(validation.source_scope_roles["TOOL:get_yield_trend"], "context_only")
        self.assertEqual(validation.source_scope_roles["TOOL:get_equipment_health"], "primary")

    def test_process_yield_requires_direct_pass_rate_evidence(self):
        selection, plan = _context("分析 CMP 最近一周良率下降")
        pass_step = next(step for step in plan.steps if step.tool == "get_process_pass_rate")
        self.assertTrue(pass_step.required)
        validation = validate_evidence(plan, selection.selected_playbook, [])
        statuses = {check.evidence_id: check.status for check in validation.evidence_checks}
        self.assertEqual(statuses["YLD-05"], "missing")

    def test_complete_required_yield_evidence_allows_supported_conclusion(self):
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
        ]

        validation = validate_evidence(plan, selection.selected_playbook, observations)

        self.assertEqual(validation.coverage["required_covered"], 3)
        self.assertEqual(validation.coverage["required_coverage_pct"], 100.0)
        self.assertEqual(validation.coverage["field_coverage_pct"], 100.0)
        self.assertFalse(validation.causal_claims_allowed)
        self.assertEqual(validation.conflicts, ())
        self.assertEqual(
            {item.evidence_id: item.status for item in validation.evidence_checks},
            {"YLD-01": "covered", "YLD-02": "covered", "YLD-03": "covered", "YLD-04": "optional_missing", "YLD-05": "optional_missing"},
        )

    def test_scope_mismatch_missing_evidence_and_low_confidence_limit_conclusion(self):
        selection, plan = _context("分析 CMP-03 最近7天 Cpk 不合格")
        capability = _observation(
            plan,
            "get_process_capability",
            [{"equipment_id": "CVD-01", "samples": 100, "cpk": 0.8}],
            arguments={"start": "2026-07-12", "end": "2026-07-18"},
        )
        excursion = _observation(plan, "get_recent_excursions", [{
            "run_time": "2026-07-17T01:00:00", "lot_id": "L1", "process_step": "CMP",
            "equipment_id": "CMP-03", "excursion_code": "CMP-THK-HI", "measurement_name": "Thickness",
            "measurement_value": 106.0, "measurement_unit": "nm", "spec_lsl": 95.0, "spec_usl": 105.0,
        }])
        knowledge = _observation(plan, "search_knowledge", [{
            "reference_id": "KB-1", "source_type": "knowledge", "source": "控制计划", "section": "CMP",
            "retrieval": {"confidence": "low", "filters": {"process_step": "CMP", "equipment_id": "CMP-03"}},
        }])

        validation = validate_evidence(
            plan,
            selection.selected_playbook,
            [capability, excursion, knowledge],
        )

        checks = {item.evidence_id: item.status for item in validation.evidence_checks}
        self.assertEqual(checks["CAP-01"], "missing")
        self.assertEqual(checks["CAP-02"], "covered")
        self.assertEqual(checks["CAP-04"], "covered")
        self.assertIn("scope_mismatch", {item.code for item in validation.risks})
        self.assertIn("low_source_confidence", {item.code for item in validation.risks})

    def test_small_samples_truncation_and_conflicting_specs_are_reported(self):
        selection, plan = _context("分析 CMP-03 最近7天 Cpk 不合格")
        rows = [
            {
                "equipment_id": "CMP-03", "samples": 12, "mean_value": 100.0, "sigma": 1.0,
                "cpk": 1.1, "metric_name": "Thickness", "metric_unit": "nm",
                "spec_lsl": 95.0, "spec_usl": 105.0,
            },
            {
                "equipment_id": "CMP-03", "samples": 12, "mean_value": 100.0, "sigma": 1.0,
                "cpk": 1.1, "metric_name": "Thickness", "metric_unit": "nm",
                "spec_lsl": 94.0, "spec_usl": 106.0,
            },
        ]
        capability = _observation(plan, "get_process_capability", rows)
        truncated = _observation(
            plan,
            "get_recent_excursions",
            [{"run_time": str(index)} for index in range(100)],
        )

        validation = validate_evidence(plan, selection.selected_playbook, [capability, truncated])

        risk_codes = {item.code for item in validation.risks}
        self.assertIn("small_sample", risk_codes)
        self.assertIn("result_truncated", risk_codes)
        self.assertEqual({item.code for item in validation.conflicts}, {"fact_conflict"})
        self.assertIn("fact_conflict", validation.reference_evidence["TOOL:S01"]["conflict_codes"])
        self.assertIn("fact_conflict", validation.reference_evidence["TOOL:get_process_capability"]["conflict_codes"])
        self.assertNotIn("fact_conflict", validation.reference_evidence["TOOL:S02"]["conflict_codes"])

    def test_reference_evidence_tracks_call_level_status_and_conflict_scope(self):
        selection, plan = _context("最近四周良率下降")
        overview = _observation(plan, "get_fab_overview", {
            "start": "2026-06-21", "end": "2026-07-18", "lots": 160,
            "wafers": 4000, "yield_pct": 91.2,
        })
        missing_cause = _observation(plan, "get_defect_pareto", [])

        validation = validate_evidence(plan, selection.selected_playbook, [overview, missing_cause])

        observed = validation.reference_evidence
        self.assertEqual(observed["TOOL:S01"]["statuses"]["YLD-01"], "partial")
        self.assertEqual(observed["TOOL:S04"]["statuses"]["YLD-03"], "partial")
        self.assertEqual(observed["TOOL:S04"]["evidence_ids"], ("YLD-03",))

    def test_native_normalized_arguments_still_match_the_declared_step_scope(self):
        selection, plan = _context("检查 ETCH-04 故障报警")
        health_step = next(step for step in plan.steps if step.tool == "get_equipment_health")
        window = {"start": health_step.parameters["start"], "end": health_step.parameters["end"]}
        health = EvidenceObservation(
            "get_equipment_health",
            {**window, "equipment_id": "ETCH-04"},
            "success",
            [{
                "equipment_id": "ETCH-04", "runs": 894, "excursions": 36,
                "avg_defect_density": 0.08, "pass_pct": 95.9, "events": 0,
                "downtime_minutes": 0, "health": "Critical",
            }],
        )
        productivity = EvidenceObservation(
            "get_equipment_productivity",
            {**window, "equipment_id": "ETCH-04"},
            "success",
            [{
                "equipment_id": "ETCH-04", "recorded_minutes": 129600,
                "productive_minutes": 103896, "productive_pct": 80.2,
                "unscheduled_down_minutes": 918, "scheduled_down_minutes": 6757,
            }],
        )

        validation = validate_evidence(plan, selection.selected_playbook, [health, productivity])

        scope_risks = [
            issue for issue in validation.risks
            if issue.code == "scope_mismatch" and issue.source_ref in {
                "TOOL:get_equipment_health", "TOOL:get_equipment_productivity",
            }
        ]
        self.assertEqual(scope_risks, [])
        self.assertIn("TOOL:S01", validation.reference_evidence)
        self.assertIn("TOOL:S02", validation.reference_evidence)
        self.assertEqual(validation.reference_evidence["TOOL:S01"]["critical_risk_codes"], ())
        self.assertEqual(
            {item.evidence_id: item.status for item in validation.evidence_checks}["EQP-01"],
            "covered",
        )

    def test_empty_result_risk_does_not_leak_to_a_sibling_call(self):
        selection, plan = _context("最近四周良率下降")
        pareto = _observation(plan, "get_defect_pareto", [{
            "defect_type": "Particle", "process_steps": "CLEAN,CVD",
            "defect_count": 120, "affected_lots": 44, "share_pct": 24.0,
        }])
        no_excursions = _observation(plan, "get_recent_excursions", [])

        validation = validate_evidence(plan, selection.selected_playbook, [pareto, no_excursions])

        self.assertEqual(validation.reference_evidence["TOOL:S04"]["critical_risk_codes"], ())
        self.assertEqual(
            validation.reference_evidence["TOOL:S05"]["critical_risk_codes"], ("empty_result",)
        )

    def test_unsupported_plan_is_not_applicable_and_prompt_is_serializable(self):
        selection, plan = _context("介绍下光刻工艺")

        validation = validate_evidence(plan, selection.selected_playbook, [])

        self.assertEqual(validation.status, "not_applicable")
        payload = json.loads(validator_system_message(validation).split("evidence_validation=", 1)[1])
        self.assertEqual(payload, validation.to_dict())

    def test_agent_injects_latest_validation_before_synthesis(self):
        requests: list[dict] = []
        events: list[dict] = []
        async def fake_stream(client, endpoint, headers, request_payload, progress, stream_state):
            requests.append(request_payload)
            return ({"role": "assistant", "content": "仅形成待验证假设。"}, {"total_tokens": 5}, "response-1")

        async def progress(event: dict) -> None:
            events.append(event)

        settings = SimpleNamespace(
            model_connection=SimpleNamespace(provider="test", api_key="test-key", base_url="https://example.test", model="test-model"),
            api_timeout_seconds=5,
            model_max_retries=0,
            model_retry_base_seconds=0.05,
        )
        capability_rows = [{
            "equipment_id": "CMP-03", "samples": 120, "mean_value": 100.0, "sigma": 1.0,
            "cpk": 1.1, "metric_name": "Thickness", "metric_unit": "nm",
            "spec_lsl": 95.0, "spec_usl": 105.0,
        }]
        with (
            patch("app.agent_runtime.service.get_settings", return_value=settings),
            patch("app.agent_runtime.service._stream_completion", new=fake_stream),
            patch.dict(agent_module.TOOL_HANDLERS, {
                "get_process_capability": lambda **_: capability_rows,
                "get_recent_excursions": lambda **_: [],
                "get_sensor_summary": lambda **_: [],
                "search_knowledge": lambda **_: [],
            }),
        ):
            result = asyncio.run(agent_module._run_agent_impl(
                "分析 CMP-03 最近7天 Cpk 不合格",
                [],
                "run-evidence-validator-test",
                progress,
            ))

        self.assertEqual(result["evidence_validation"]["coverage"]["required_covered"], 1)
        self.assertNotIn("allowed_conclusion_strength", result["evidence_validation"])
        self.assertEqual(len(requests), 1)
        self.assertEqual(
            [tool["function"]["name"] for tool in requests[0]["tools"]],
            ["submit_analysis"],
        )
        latest_payload = json.loads(requests[0]["messages"][-1]["content"])
        self.assertEqual(latest_payload["validation"]["coverage"]["required_covered"], 1)
        self.assertTrue(any(event.get("stage") == "validation" for event in events))


if __name__ == "__main__":
    unittest.main()
