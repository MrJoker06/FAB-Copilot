from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[2]
WORKSPACE_DIR = PROJECT_DIR.parent.parent
APP_VERSION = "20260820-2"


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key:
            os.environ.setdefault(key, value)


# ``setdefault`` keeps the first value seen, so load order is the precedence:
# process environment > project ``.env`` > workspace ``.env``.
_load_env(Path(os.getenv("FAB_PROJECT_ENV_FILE", PROJECT_DIR / ".env")))
_load_env(Path(os.getenv("FAB_WORKSPACE_ENV_FILE", WORKSPACE_DIR / ".env")))

ALLOWED_MODELS = ("deepseekv4-flash", "deepseekv4-pro")
MODEL_API_NAMES = {
    "deepseekv4-flash": "deepseek-v4-flash",
    "deepseekv4-pro": "deepseek-v4-pro",
}

# Per-model overrides keep local and cloud credentials configured at the same
# time.  The suffix is the catalog id uppercased, with every non-alphanumeric
# character replaced by ``_`` (qwen38-27b-q4km -> QWEN38_27B_Q4KM).
MODEL_API_KEY_OVERRIDE_PREFIX = "FAB_MODEL_API_KEY__"


def model_api_key(model_id: str, provider: str, *, model_specific: bool = False) -> str:
    """Resolve the server-managed key for one catalog entry.

    Precedence: per-model override, provider-native key, then the global
    ``FAB_MODEL_API_KEY`` fallback.  Keys stay in the environment; the catalog
    never stores them.
    """
    suffix = re.sub(r"[^A-Za-z0-9]+", "_", model_id.strip()).strip("_").upper()
    if suffix:
        override = os.getenv(f"{MODEL_API_KEY_OVERRIDE_PREFIX}{suffix}", "").strip()
        if override:
            return override
    if model_specific:
        return ""
    if provider.strip().lower() == "deepseek":
        deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if deepseek_key:
            return deepseek_key
    return os.getenv("FAB_MODEL_API_KEY", "").strip() or os.getenv(
        "DEEPSEEK_API_KEY", ""
    ).strip()


@dataclass(frozen=True)
class ModelConnection:
    provider: str
    api_key: str = field(repr=False)
    base_url: str
    model: str
    context_profile: dict | None = field(default=None, compare=False)
    api_format: str = "openai_chat"
    credential_optional: bool = False


@dataclass(frozen=True)
class Settings:
    database_path: Path
    manufacturing_database_path: Path
    equipment_database_path: Path
    quality_database_path: Path
    knowledge_database_path: Path
    agent_database_path: Path
    model_connection: ModelConnection
    api_timeout_seconds: float
    model_context_timeout_seconds: float
    model_max_retries: int
    model_retry_base_seconds: float
    model_circuit_failure_threshold: int
    model_circuit_cooldown_seconds: int
    model_circuit_recovery_lease_seconds: int
    personal_knowledge_storage_path: Path
    personal_knowledge_user_id: str
    personal_knowledge_api_token: str
    personal_knowledge_max_upload_bytes: int
    enterprise_mode: bool
    enterprise_data_provider: str
    factory_search_backend: str
    enterprise_default_tenant_id: str
    enterprise_default_user_id: str
    enterprise_require_identity: bool
    enterprise_mock_seed: int
    enterprise_mock_virtual_lots: int
    enterprise_mock_cursor_secret: str
    admin_api_token: str
    # Opt-in chat-template compatibility mode (``FAB_CHAT_TEMPLATE_COMPAT``);
    # defaulted so explicitly constructed settings snapshots stay valid.
    chat_template_compat: str | None = None
    tool_result_database_path: Path | None = None
    personal_database_path: Path | None = None
    require_verified_identity: bool = False
    agent_state_postgresql_dsn: str = ""
    employee_login_mode: str = "off"
    initial_super_admin_id: str = ""


def get_settings() -> Settings:
    database_value = os.getenv("FAB_DATABASE_PATH", "data/fab_history.db")
    database_path = Path(database_value)
    if not database_path.is_absolute():
        database_path = PROJECT_DIR / database_path
    database_dir_value = os.getenv("FAB_DATABASE_DIR", "data/departments")
    database_dir = Path(database_dir_value)
    if not database_dir.is_absolute():
        database_dir = PROJECT_DIR / database_dir

    def department_path(variable: str, filename: str) -> Path:
        value = os.getenv(variable)
        path = Path(value) if value else database_dir / filename
        return path if path.is_absolute() else PROJECT_DIR / path

    runtime_dir = Path(os.getenv("FAB_RUNTIME_DATABASE_DIR", "runtime/local/state"))
    if not runtime_dir.is_absolute():
        runtime_dir = PROJECT_DIR / runtime_dir

    def runtime_path(variable: str, filename: str) -> Path:
        value = os.getenv(variable)
        path = Path(value) if value else runtime_dir / filename
        return path if path.is_absolute() else PROJECT_DIR / path

    agent_path = runtime_path("FAB_AGENT_DATABASE_PATH", "ai_operations.db")
    generic_model = os.getenv("FAB_MODEL_NAME")
    legacy_model = os.getenv("DEEPSEEK_MODEL", "")
    if generic_model is not None:
        model = generic_model.strip() or MODEL_API_NAMES[ALLOWED_MODELS[0]]
        model = MODEL_API_NAMES.get(model, model)
    else:
        configured_alias = next(
            (alias for alias, api_name in MODEL_API_NAMES.items() if api_name == legacy_model),
            legacy_model,
        )
        default_alias = configured_alias if configured_alias in ALLOWED_MODELS else ALLOWED_MODELS[0]
        model = MODEL_API_NAMES[default_alias]
    base_url = (
        os.getenv("FAB_MODEL_BASE_URL")
        or os.getenv("DEEPSEEK_BASE_URL")
        or "https://api.deepseek.com"
    ).strip().rstrip("/") or "https://api.deepseek.com"
    connection = ModelConnection(
        provider=os.getenv("FAB_MODEL_PROVIDER", "deepseek").strip().lower() or "deepseek",
        api_key=os.getenv("FAB_MODEL_API_KEY", os.getenv("DEEPSEEK_API_KEY", "")).strip(),
        base_url=base_url,
        model=model,
    )
    personal_storage = Path(os.getenv("FAB_PERSONAL_KNOWLEDGE_STORAGE_PATH", "data/personal_knowledge"))
    if not personal_storage.is_absolute():
        personal_storage = PROJECT_DIR / personal_storage
    return Settings(
        database_path=database_path,
        manufacturing_database_path=department_path("FAB_MANUFACTURING_DATABASE_PATH", "manufacturing_operations.db"),
        equipment_database_path=department_path("FAB_EQUIPMENT_DATABASE_PATH", "equipment_engineering.db"),
        quality_database_path=department_path("FAB_QUALITY_DATABASE_PATH", "yield_quality.db"),
        knowledge_database_path=department_path("FAB_KNOWLEDGE_DATABASE_PATH", "process_knowledge.db"),
        agent_database_path=agent_path,
        model_connection=connection,
        api_timeout_seconds=float(os.getenv("API_TIMEOUT_MS", "60000")) / 1000,
        model_context_timeout_seconds=max(1.0, min(float(os.getenv("MODEL_CONTEXT_TIMEOUT_MS", "15000")) / 1000, 60.0)),
        model_max_retries=max(0, min(int(os.getenv("MODEL_MAX_RETRIES", "2")), 4)),
        model_retry_base_seconds=max(0.05, min(float(os.getenv("MODEL_RETRY_BASE_MS", "500")) / 1000, 5.0)),
        model_circuit_failure_threshold=max(1, min(int(os.getenv("MODEL_CIRCUIT_FAILURE_THRESHOLD", "3")), 10)),
        model_circuit_cooldown_seconds=max(1, min(int(os.getenv("MODEL_CIRCUIT_COOLDOWN_SECONDS", "60")), 3600)),
        model_circuit_recovery_lease_seconds=max(1, min(int(os.getenv("MODEL_CIRCUIT_RECOVERY_LEASE_SECONDS", "120")), 3600)),
        personal_knowledge_storage_path=personal_storage,
        personal_knowledge_user_id=os.getenv("FAB_PERSONAL_KNOWLEDGE_USER_ID", "local-user").strip() or "local-user",
        personal_knowledge_api_token=os.getenv("FAB_PERSONAL_KNOWLEDGE_API_TOKEN", "").strip(),
        personal_knowledge_max_upload_bytes=max(
            1024,
            min(int(os.getenv("FAB_PERSONAL_KNOWLEDGE_MAX_UPLOAD_BYTES", str(50 * 1024 * 1024))), 500 * 1024 * 1024),
        ),
        enterprise_mode=os.getenv("FAB_ENTERPRISE_MODE", "true").strip().lower() in {"1", "true", "yes", "on"},
        enterprise_data_provider=os.getenv("FAB_DATA_PROVIDER", "synthetic").strip().lower() or "synthetic",
        factory_search_backend=os.getenv("FAB_FACTORY_SEARCH_BACKEND", "sqlite").strip().lower() or "sqlite",
        enterprise_default_tenant_id=os.getenv("FAB_DEFAULT_TENANT_ID", "demo-fab").strip() or "demo-fab",
        enterprise_default_user_id=os.getenv(
            "FAB_DEFAULT_USER_ID",
            os.getenv("FAB_PERSONAL_KNOWLEDGE_USER_ID", "local-user"),
        ).strip() or "local-user",
        enterprise_require_identity=os.getenv("FAB_REQUIRE_IDENTITY", "false").strip().lower() in {"1", "true", "yes", "on"},
        require_verified_identity=os.getenv("FAB_REQUIRE_VERIFIED_IDENTITY", "false").strip().lower() in {"1", "true", "yes", "on"},
        employee_login_mode=os.getenv("FAB_EMPLOYEE_LOGIN_MODE", "off").strip().lower(),
        initial_super_admin_id=os.getenv("FAB_INITIAL_SUPER_ADMIN_ID_NO", "").strip(),
        agent_state_postgresql_dsn=os.getenv("FAB_AGENT_STATE_POSTGRESQL_DSN", "").strip(),
        enterprise_mock_seed=int(os.getenv("FAB_MOCK_SEED", "20260717")),
        enterprise_mock_virtual_lots=max(100_000, int(os.getenv("FAB_MOCK_VIRTUAL_LOTS", "25000000"))),
        enterprise_mock_cursor_secret=os.getenv("FAB_MOCK_CURSOR_SECRET", "fab-insight-local-demo-secret").strip()
        or "fab-insight-local-demo-secret",
        admin_api_token=os.getenv("FAB_ADMIN_API_TOKEN", "").strip(),
        chat_template_compat=os.getenv("FAB_CHAT_TEMPLATE_COMPAT", "").strip() or None,
        tool_result_database_path=runtime_path("FAB_TOOL_RESULT_DATABASE_PATH", "tool_results.db") if os.getenv("FAB_TOOL_RESULT_DATABASE_PATH") else agent_path.with_name("tool_results.db"),
        personal_database_path=runtime_path("FAB_PERSONAL_DATABASE_PATH", "personal_knowledge.db") if os.getenv("FAB_PERSONAL_DATABASE_PATH") else agent_path.with_name("personal_knowledge.db"),
    )
