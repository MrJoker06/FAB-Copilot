"""Build explicitly isolated environments for local FAB development modes.

This module deliberately does not start an application.  Launchers and test
harnesses use it to ensure an isolated instance cannot inherit a workstation's
model credentials, project ``.env`` files, or application state.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


_PRESERVED = {
    "ALLUSERSPROFILE",
    "APPDATA",
    "COMSPEC",
    "CONDA_EXE",
    "CONDA_PREFIX",
    "HOME",
    "HOMEDRIVE",
    "HOMEPATH",
    "LANG",
    "LOCALAPPDATA",
    "PATH",
    "PATHEXT",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "TEMP",
    "TERM",
    "TMP",
    "USERPROFILE",
    "VIRTUAL_ENV",
    "WINDIR",
}
_BLOCKED_PREFIXES = (
    "ANTHROPIC_",
    "AZURE_",
    "DEEPSEEK_",
    "FAB_",
    "GOOGLE_",
    "OLLAMA_",
    "OPENAI_",
    "QWEN_",
    "VLLM_",
)


def _clean_parent_environment() -> dict[str, str]:
    """Keep process essentials and discard application or model configuration."""
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() in _PRESERVED
        and not key.upper().startswith(_BLOCKED_PREFIXES)
    }


def isolated_environment(
    root: Path,
    instance: Path,
    *,
    mode: str,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return a clean environment whose mutable paths all live in *instance*.

    ``mode`` is intentionally explicit.  Only ``preview`` and ``ldap-test``
    are accepted, so a caller cannot accidentally use this helper as a route
    into a regular workstation instance.
    """
    if mode not in {"preview", "ldap-test"}:
        raise ValueError("isolated mode must be preview or ldap-test")
    root = root.resolve()
    instance = instance.resolve()
    # Runtime instances normally live below the checkout's ignored ``runtime/``
    # folder.  Reject only a source root or an ancestor of it.
    if instance == root or instance in root.parents:
        raise ValueError("isolated instance must not overlap the project source")

    config = instance / "config"
    state = instance / "state"
    departments = instance / "data" / "departments"
    data = instance / "data"
    for directory in (config, state, departments, data / "personal_knowledge", instance / "logs"):
        directory.mkdir(parents=True, exist_ok=True)

    env = _clean_parent_environment()
    env.update(
        {
            "PYTHONDONTWRITEBYTECODE": "1",
            "FAB_ISOLATED_ROOT": str(instance),
            "FAB_ISOLATED_MODE": mode,
            # These files intentionally do not exist.  settings.py therefore
            # cannot inherit either project or workspace credentials.
            "FAB_PROJECT_ENV_FILE": str(config / "no-project.env"),
            "FAB_WORKSPACE_ENV_FILE": str(config / "no-workspace.env"),
            "FAB_INSTANCE_ROOT": str(instance),
            "FAB_INSTANCE_ID": instance.name,
            "FAB_DATABASE_PATH": str(data / "fab_history.db"),
            "FAB_DATABASE_DIR": str(departments),
            "FAB_MANUFACTURING_DATABASE_PATH": str(departments / "manufacturing_operations.db"),
            "FAB_EQUIPMENT_DATABASE_PATH": str(departments / "equipment_engineering.db"),
            "FAB_QUALITY_DATABASE_PATH": str(departments / "yield_quality.db"),
            "FAB_KNOWLEDGE_DATABASE_PATH": str(departments / "process_knowledge.db"),
            "FAB_RUNTIME_DATABASE_DIR": str(state),
            "FAB_AGENT_DATABASE_PATH": str(state / "ai_operations.db"),
            "FAB_PERSONAL_DATABASE_PATH": str(state / "personal_knowledge.db"),
            "FAB_TOOL_RESULT_DATABASE_PATH": str(state / "tool_results.db"),
            "FAB_PERSONAL_KNOWLEDGE_STORAGE_PATH": str(data / "personal_knowledge"),
            "FAB_REPORT_DIRECTORY_PATH": str(config / "report_directory.json"),
            "FAB_SHARED_DOCUMENTS_ROOT": str(data / "shared_documents"),
            "FAB_MODEL_CREDENTIALS_PATH": str(config / "model_credentials.json"),
            "FAB_LOCAL_MODELS_PATH": str(config / "local_models.json"),
            "FAB_MODEL_PROVIDER": "preview",
            "FAB_MODEL_BASE_URL": "http://127.0.0.1:9",
            "FAB_MODEL_API_KEY": "",
            "FAB_DATA_PROVIDER": "synthetic",
            "FAB_FACTORY_SEARCH_BACKEND": "sqlite",
            "FAB_SHARED_OCR": "off",
            "FAB_DEFAULT_TENANT_ID": "preview-fab",
            "FAB_DEFAULT_USER_ID": "MOCK014",
            "FAB_ENTERPRISE_MODE": "true",
            "FAB_REQUIRE_VERIFIED_IDENTITY": "false",
            "AGENT_LOG_PATH": str(instance / "logs" / "agent_events.jsonl"),
            "AGENT_RUN_LOG_DIR": str(instance / "logs" / "agent"),
        }
    )
    if extra:
        env.update({key: str(value) for key, value in extra.items()})
    return env
