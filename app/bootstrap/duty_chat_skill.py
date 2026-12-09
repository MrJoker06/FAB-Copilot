"""Bind one optional, catalog-authorized Skill to a duty chat turn."""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace

from app.agent_runtime.definition import AgentDefinition, ComponentReference
from app.intent_runtime.contracts import IntentRoute
from app.intent_runtime.routing import route_question
from app.planning_runtime.contracts import PlanBudget
from app.skills.contracts import SkillPackageError
from app.skills.standard import StandardSkill
from app.skills.versions import parse_version_requirement

from . import capability_catalog as catalog
from .skill_assembly import (
    SkillAssemblyConfiguration,
    SkillAssemblyError,
    SkillBinding,
    SkillExecutionRequest,
    resolve_skill_binding,
)

_REQUEST_STANDARD_WORKFLOW = re.compile(
    r"按(?:照)?.{0,20}(?:标准流程|排查流程|已发布技能).{0,20}(?:排查|执行|处理|诊断)"
)
_active: ContextVar[ChatSkillRequest | None] = ContextVar(
    "duty_chat_skill", default=None
)


class DutySkillError(ValueError):
    def __init__(self, code, message, status=403):
        super().__init__(message)
        self.code = code
        self.status = status


def _installed(principal, name, *, required, rules=None):
    rules = catalog.policies() if rules is None else rules
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
        or "analyst" not in getattr(principal, "roles", ())
        or principal.tenant_id != catalog.get_settings().enterprise_default_tenant_id
        or not catalog.skill_allowed(name, principal, rules)
    ):
        if required:
            raise DutySkillError("CAPABILITY_DENIED", "当前身份无法使用所选技能。")
        return None
    try:
        root = catalog.skill_path(name, rules)
        skill = None if root.is_symlink() else catalog.inspect_skill(root)
    except (OSError, SkillPackageError):
        skill = None
    manifest = skill.manifest if skill else None
    if not (
        manifest
        and manifest.skill_id == name
        and manifest.status == "published"
        and catalog.workflow_for(manifest) is not None
        and "ready" in manifest.execution_modes
    ):
        if required:
            raise DutySkillError(
                "SKILL_UNAVAILABLE", "所选技能的已发布工作流不可用。", 409
            )
        return None
    installed = catalog.installed_tools()
    if not all(
        (tool := installed.get(item.name)) is not None
        and parse_version_requirement(item.version).matches(tool.definition.version)
        and catalog.tool_allowed(item.name, principal, rules)
        for item in manifest.tools
    ):
        if required:
            raise DutySkillError(
                "SKILL_DEPENDENCY_UNAVAILABLE",
                "所选技能的依赖工具不可用或未获授权。",
                409,
            )
        return None
    return skill


def require_skill(principal, name):
    """Validate an explicit selection or a cached Skill response."""
    return _installed(principal, name, required=True)


def allowed_history(history, principal):
    """Keep revoked Skill answers out of the model history."""
    allowed = []
    checked = {}
    for message in history or ():
        metadata = message.get("metadata")
        skill = metadata.get("skill_execution") if isinstance(metadata, dict) else None
        if message.get("role") == "assistant" and isinstance(skill, dict):
            name = skill.get("id")
            if not isinstance(name, str):
                continue
            if name not in checked:
                checked[name] = _installed(principal, name, required=False) is not None
            if not checked[name]:
                continue
        allowed.append(message)
    return allowed


@dataclass(slots=True)
class DutyChatSkill:
    principal: object
    package: StandardSkill
    origin: str
    question: str
    route: IntentRoute
    binding: SkillBinding | None = None
    missing: tuple[str, ...] = ()

    @property
    def tools(self):
        return frozenset(item.name for item in self.package.manifest.tools)

    @property
    def workflow(self):
        return catalog.workflow_for(self.package.manifest)

    @property
    def title(self):
        return getattr(self.workflow, "chat_title", self.package.manifest.title)

    def authorized(self):
        from .conversation_access import current_turn, scoped_principal

        guard = current_turn()
        principal = scoped_principal(guard.check(), guard.departments) if guard else self.principal
        rules = catalog.policies()
        current = _installed(principal, self.package.manifest.skill_id, required=False, rules=rules)
        return bool(current and current.root == self.package.root and current.manifest == self.package.manifest)

    def require_current(self):
        if not self.authorized():
            raise DutySkillError(
                "CAPABILITY_DENIED", "技能或依赖已停用，或当前身份的权限已撤销。"
            )

    def planning(self, route, default_plan):
        self.require_current()
        clarify = getattr(self.workflow, "clarification_questions", None)
        questions = clarify(self.question, route) if clarify else {}
        if questions:
            self.missing = tuple(questions)
            return replace(
                default_plan,
                status="clarification_required",
                steps=(),
                budget=PlanBudget(0, 0, 0, 0, {}, 0, 0),
                required_evidence_ids=(),
                missing_inputs=self.missing,
                clarification_questions=tuple(questions.values()),
                reason="Skill 运行范围尚未确认。",
            )
        try:
            plan = self.workflow.build(self.question, route)
        except ValueError as error:
            raise DutySkillError(
                "SKILL_UNAVAILABLE", "当前请求无法生成技能执行计划。", 409
            ) from error
        self.route = route
        if plan.status == "clarification_required":
            self.missing = plan.missing_inputs
        elif plan.status != "ready":
            raise DutySkillError("SKILL_UNAVAILABLE", "所选技能无法生成可执行计划。", 409)
        return plan

    def bind(self, planned, registry):
        self.require_current()
        bindings = tuple(registry.resolve(name) for name in sorted(self.tools))
        manifest = self.package.manifest
        host = ComponentReference("duty-chat", "1.0.0")
        definition = AgentDefinition(
            "duty-chat",
            "1.0.0",
            "analyst",
            self.title,
            tuple(
                ComponentReference(binding.definition.name, binding.definition.version)
                for binding in bindings
            ),
            host,
            host,
            (ComponentReference(manifest.skill_id, manifest.version),),
        )
        try:
            self.binding = resolve_skill_binding(
                definition,
                SkillAssemblyConfiguration((self.package.root,), (self.workflow,)),
                SkillExecutionRequest(self.question, self.route, "ready"),
                bindings,
                self.tools,
            )
            if (
                self.binding.plan != planned
                or self.binding.snapshot.manifest != manifest
            ):
                raise SkillAssemblyError("skill changed during preparation")
        except SkillAssemblyError as error:
            raise DutySkillError(
                "SKILL_UNAVAILABLE", "所选技能无法装配，请检查发布版本和工具依赖。", 409
            ) from error

    def metadata(self):
        self.require_current()
        metadata = {
            "id": self.package.manifest.skill_id,
            "title": self.title,
            "version": self.package.manifest.version,
            "workflow_version": self.workflow.version,
            "selection": self.origin,
            "status": "clarification" if self.missing else "executed" if self.binding else "not_executed",
        }
        if self.missing:
            metadata["missing_inputs"] = list(self.missing)
            context = getattr(self.workflow, "clarification_context", None)
            if context is not None:
                metadata["clarification_context"] = context(self.question, self.route, self.missing)
        return metadata


@dataclass(slots=True)
class ChatSkillRequest:
    principal: object
    selected: DutyChatSkill | None

    def resolve_automatic(self, routing):
        if self.selected is not None:
            return
        route = routing.intent_route
        rules = catalog.policies()
        matches = []
        for kind, name in rules:
            if kind != "skill":
                continue
            package = _installed(self.principal, name, required=False, rules=rules)
            if package is not None and catalog.workflow_for(package.manifest).matches(routing.analysis_question, route):
                matches.append(package)
        if len(matches) == 1:
            self.selected = DutyChatSkill(self.principal, matches[0], "automatic", routing.analysis_question, route)
        elif len(matches) > 1:
            raise DutySkillError("SKILL_SELECTION_REQUIRED", "有多项技能适用，请手动选择。", 409)
        elif _REQUEST_STANDARD_WORKFLOW.search(routing.analysis_question):
            raise DutySkillError("SKILL_UNAVAILABLE", "当前没有适用且获准的标准排查技能。", 409)

    @contextmanager
    def activate(self):
        token = _active.set(self)
        try:
            yield
        finally:
            _active.reset(token)


def current_chat_skill_request():
    return _active.get()


def current_chat_skill():
    request = current_chat_skill_request()
    return request.selected if request is not None else None


def choose_chat_skill(question, selected, principal, history):
    """Honor explicit or narrowly recognized clarification replies."""
    prior = None
    if selected:
        package = require_skill(principal, selected)
    else:
        last = history[-1] if history else {}
        if last.get("role") != "assistant":
            return None
        prior = (last.get("metadata") or {}).get("skill_execution")
        if not isinstance(prior, dict) or prior.get("status") != "clarification":
            return None
        package = _installed(principal, prior.get("id"), required=False)
        if package is None or package.manifest.version != prior.get("version"):
            return None
    workflow = catalog.workflow_for(package.manifest)
    if prior is not None and prior.get("workflow_version") != workflow.version:
        return None
    route = route_question(question)
    prepare = getattr(workflow, "prepare_chat_input", None)
    if prepare:
        prepared = prepare(question, route, prior)
        if prepared is None:
            if prior is None:
                raise DutySkillError("SKILL_UNAVAILABLE", "所选技能不适用于本轮输入。", 409)
            return None
        question, route = prepared
    elif prior is not None:
        return None
    return DutyChatSkill(principal, package, "followup" if prior else "manual", question, route)
