"""Explicit composition of existing diagnostic evidence with the pure evaluator."""

from __future__ import annotations
from dataclasses import replace
from ..evidence.validator import (
    assess_validation,
    validate_evidence as evaluate_evidence,
)
from ..skills.policies.capability import policy_for, policy_from_requirements
from ..skills.policies.duty_reports import synthesize_duty_lookup as synthesize_duty_lookup
from ..skills.policies.manufacturing import lookup_requirements


def validate_evidence(
    plan, playbook, observations, *, step_matcher=None, policy_version="2.0.0"
):
    policy = (
        policy_for(playbook, version=policy_version) if playbook is not None else None
    )
    if getattr(plan, "evidence_profile", None):
        return validate_planned_evidence(
            plan, observations, step_matcher=step_matcher, policy_version=policy_version,
        )
    return _validate(plan, policy, plan.playbook_id, observations, step_matcher, policy_version)


def validate_planned_evidence(plan, observations, *, step_matcher=None, policy_version="2.0.0"):
    profile = getattr(plan, "evidence_profile", None)
    policy = None
    if profile is not None:
        try:
            requirements = lookup_requirements(profile)
        except KeyError:
            pass
        else:
            policy = policy_from_requirements(profile, requirements, version=policy_version)
    return _validate(plan, policy, profile, observations, step_matcher, policy_version)


def _validate(plan, policy, expected_policy, observations, step_matcher, policy_version):
    if policy is None and plan.status == "ready" and expected_policy:
        return replace(
            assess_validation(plan, None, []),
            assessment_status="check_failed",
            assessment_reason="required_policy_missing",
            policy_ref={"component_id": expected_policy, "version": policy_version},
        )
    return assess_validation(
        plan,
        policy,
        observations,
        evaluate=lambda: evaluate_evidence(
            plan, policy, observations, step_matcher=step_matcher
        ),
    )
