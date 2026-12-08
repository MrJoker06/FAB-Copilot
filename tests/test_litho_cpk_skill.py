"""Acceptance tests for the opt-in lithography Cpk Skill."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from app.bootstrap.litho_cpk_demo import run_litho_cpk_demo_sync
from app.bootstrap.litho_cpk_workflow import LithoCpkWorkflow
from app.intent_runtime.routing import route_question


class LithoCpkSkillTests(unittest.TestCase):
    def test_ready_uses_existing_named_plan_and_all_native_fake_tools(self) -> None:
        result = run_litho_cpk_demo_sync("ready")
        plan = result["plan"]
        self.assertIsNone(plan.playbook_id)
        self.assertIsNone(plan.playbook_version)
        self.assertEqual(
            [item["tool"] for item in result["trace"]],
            [
                "get_process_capability",
                "get_recent_excursions",
                "get_sensor_summary",
                "search_knowledge",
                "get_capability_trend",
            ],
        )
        self.assertEqual(result["metadata"]["skill_id"], "litho-cpk-diagnostic")
        self.assertEqual(result["metadata"]["skill_version"], "2.0.1")
        self.assertEqual(result["metadata"]["evidence_policy_status"], "configured")
        self.assertEqual(len(result["model_context"]), 1)
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(result["guard"].total_calls, 5)
        self.assertEqual(result["validation"].status, "validated")

    def test_weekly_trend_is_optional_and_shift_requests_require_dates(self) -> None:
        workflow = LithoCpkWorkflow()
        question = "排查过去7天光刻 Cpk 异常的原因"
        plan = workflow.build(question, route_question(question))
        trend = next(step for step in plan.steps if step.tool == "get_capability_trend")
        self.assertFalse(trend.required)
        self.assertEqual(trend.evidence_ids, ())
        self.assertTrue(plan.required_evidence_ids)
        shift = "排查光刻本班 Cpk 异常"
        self.assertIn("日期", workflow.clarification_questions(shift, route_question(shift))["time_range"])
        # Both legacy and current persisted clarification messages resume with the original dates.
        interval = {"start": "2026-08-06", "end": "2026-08-07"}
        for stored in ({"confirmed_time_range": interval}, {"clarification_context": {"confirmed_time_range": interval}}):
            with self.subTest(stored=stored):
                _, route = workflow.prepare_chat_input(
                    "整个光刻", route_question("整个光刻"), {"missing_inputs": ["process_step"], **stored},
                )
                self.assertEqual((route.time_range.start, route.time_range.end), tuple(interval.values()))

    def test_loop_uses_the_same_guarded_plan(self) -> None:
        result = run_litho_cpk_demo_sync("loop")
        self.assertEqual(
            [item["tool"] for item in result["trace"]],
            [step.tool for step in result["plan"].steps],
        )
        self.assertEqual(result["validation"].plan_id, result["plan"].plan_id)
        self.assertEqual(result["model_calls"], 2)
        self.assertIn("lithography", result["model_context"][0].content.lower())
        request = result["model_requests"][1]
        self.assertEqual(
            [message.role for message in request.messages[-7:]],
            ["user", "assistant", *["tool"] * 5],
        )
        self.assertEqual(
            result["source_calls"],
            {
                "process_diagnostics": 2,
                "operational_reports": 1,
                "knowledge_search": 1,
                "capability_trend": 1,
            },
        )

    def test_explicit_resource_is_real_model_context_only(self) -> None:
        result = run_litho_cpk_demo_sync(
            "loop", resources=("references/cpk_context.md",)
        )
        self.assertEqual(len(result["model_context"]), 2)
        self.assertIn("references/cpk_context.md", result["model_context"][1].content)
        self.assertIn("references/cpk_context.md", result["metadata"]["loaded_paths"])
        self.assertIn("|", result["metadata"]["loaded_resources"])
        self.assertTrue(
            any(
                "references/cpk_context.md" in message.content
                for message in result["model_requests"][0].messages
            )
        )

    def test_viewer_is_denied_before_fake_sources_are_fetched(self) -> None:
        result = run_litho_cpk_demo_sync("ready", role="viewer")
        self.assertEqual(
            result["source_calls"],
            {
                "process_diagnostics": 0,
                "operational_reports": 0,
                "knowledge_search": 0,
                "capability_trend": 0,
            },
        )
        self.assertTrue(all(item["status"] == "blocked" for item in result["trace"]))
        self.assertEqual(result["guard"].total_calls, 0)

    def test_declared_acceptance_refs_match_the_controlled_binding(self) -> None:
        asset = (
            Path(__file__).parents[1]
            / "app"
            / "skills"
            / "litho-cpk-diagnostic"
            / "scenarios"
            / "acceptance.json"
        )
        acceptance = json.loads(asset.read_text(encoding="utf-8"))
        result = run_litho_cpk_demo_sync("ready")
        self.assertNotIn("expected_playbook", acceptance)
        self.assertEqual(acceptance["expected_tools"], [step.tool for step in result["plan"].steps])
        self.assertEqual(acceptance["required_evidence"], list(result["plan"].required_evidence_ids))
        self.assertEqual(
            acceptance["workflow"],
            {
                "component_id": result["metadata"]["workflow_id"],
                "version": result["metadata"]["workflow_version"],
            },
        )
        self.assertEqual(
            acceptance["evidence_policy"],
            {
                "component_id": result["metadata"]["evidence_policy_id"],
                "version": result["metadata"]["evidence_policy_version"],
            },
        )


if __name__ == "__main__":
    unittest.main()
