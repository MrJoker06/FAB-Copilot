from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from app.core.shift_schedule import CHECK_REFERENCE_PATTERN
from app.model_gateway.api_formats import ApiFormat

ThinkingEffort = Annotated[str, StringConstraints(max_length=24, pattern=r"^[a-z][a-z0-9_-]*$")]
ThinkingDialect = Literal["qwen", "deepseek", "openai"]


ModuleId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[\p{L}\p{N}_-]+$")]


class FolderAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: ModuleId
    readers: list[ModuleId] = Field(default_factory=list, max_length=100)


class ModulePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    modules: list[ModuleId] = Field(max_length=100)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=2, max_length=4000)
    attachment_ids: list[Annotated[str, StringConstraints(pattern=r"^img_[0-9a-f]{32}$")]] = Field(
        default_factory=list, max_length=4)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    session_id: str | None = None
    client_message_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    thinking: StrictBool = False
    thinking_effort: ThinkingEffort | None = None
    tool_result_ref: str | None = Field(default=None, pattern=r"^tr_[a-f0-9]{32}$")
    tool_result_cursor: str | None = Field(default=None, min_length=1, max_length=2048)
    analysis_ref: str | None = Field(default=None, pattern=r"^lca_[a-f0-9]{32}$")
    duty_check_ref: str | None = Field(default=None, pattern=CHECK_REFERENCE_PATTERN, max_length=100)

    skill_id: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    skill_version: str | None = Field(default=None, max_length=48, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    query_departments: list[ModuleId] = Field(default_factory=list, max_length=7)
    equipment_id: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def result_cursor_requires_reference(self):
        if self.attachment_ids:
            if (not self.message.strip() or len(set(self.attachment_ids)) != len(self.attachment_ids)
                    or self.history or self.query_departments or self.equipment_id or self.skill_id
                    or self.duty_check_ref or self.analysis_ref or self.tool_result_ref):
                raise ValueError("请单独发送问题与不重复的图片，不能与其他附件或技能组合。")
        if self.skill_version and not self.skill_id:
            raise ValueError("skill_version requires skill_id")
        if self.tool_result_cursor is not None and self.tool_result_ref is None:
            raise ValueError("tool_result_cursor requires tool_result_ref")
        if self.analysis_ref is not None and self.tool_result_ref is not None:
            raise ValueError("analysis_ref cannot be combined with tool_result_ref")
        if self.duty_check_ref and (self.analysis_ref or self.tool_result_ref or self.skill_id):
            raise ValueError("duty_check_ref cannot be combined with saved result references or skill_id")
        if self.skill_id is not None and (self.analysis_ref or self.tool_result_ref):
            raise ValueError("skill_id cannot be combined with saved result references")
        return self


class StreamTelemetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=8, max_length=64)
    read_chunks: int = Field(default=0, ge=0, le=100000)
    progress_events: int = Field(default=0, ge=0, le=100000)
    answer_events: int = Field(default=0, ge=0, le=100000)
    answer_chars: int = Field(default=0, ge=0, le=1000000)
    max_read_gap_ms: float = Field(default=0, ge=0, le=3600000)
    max_buffer_pending: int = Field(default=0, ge=0, le=1000000)
    render_frames: int = Field(default=0, ge=0, le=100000)
    max_render_ms: float = Field(default=0, ge=0, le=3600000)
    total_render_ms: float = Field(default=0, ge=0, le=3600000)
    hidden_resumes: int = Field(default=0, ge=0, le=10000)
    stable_appends: int = Field(default=0, ge=0, le=100000)
    tail_replacements: int = Field(default=0, ge=0, le=100000)
    stream_resets: int = Field(default=0, ge=0, le=10000)
    max_tail_chars: int = Field(default=0, ge=0, le=1000000)
    max_visible_step: int = Field(default=0, ge=0, le=1000000)
    final_match: bool = False
    duration_ms: float = Field(default=0, ge=0, le=3600000)


class ModelConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=2, max_length=64)


class ResultStorageSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class ReasoningPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_format: ApiFormat
    provider: Literal["deepseek", "openai-compatible"]
    provider_model: str = Field(max_length=120)
    reasoning_dialect: ThinkingDialect | None = None
    thinking: StrictBool
    thinking_controls: dict | None = None
    levels: list[ThinkingEffort] = Field(max_length=17)


class ModelDiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: str = Field(max_length=500, pattern=r"^https?://")
    provider_model: str = Field(min_length=1, max_length=120)
    model_id: str | None = Field(default=None, max_length=64)


class ModelCapabilitiesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    streaming: StrictBool = True
    tool_calls: StrictBool = True
    thinking: StrictBool = False
    native_multimodal: StrictBool = False
    thinking_effort: ThinkingEffort | None = None
    thinking_effort_options: list[ThinkingEffort] | None = Field(default=None, max_length=16)
    thinking_controls: dict | None = None
    reasoning_dialect: ThinkingDialect | None = None
    model_context_tokens: int | None = Field(default=None, strict=True, ge=1, le=2147483647)
    deployment_context_tokens: int | None = Field(default=None, strict=True, ge=1, le=2147483647)


class AdminModelPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_format: ApiFormat | None = None
    model_id: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=2, max_length=100)
    provider: str = Field(pattern=r"^(deepseek|openai-compatible)$")
    provider_model: str = Field(min_length=2, max_length=120)
    base_url: str = Field(min_length=8, max_length=500, pattern=r"^https?://")
    capabilities: ModelCapabilitiesRequest = Field(default_factory=ModelCapabilitiesRequest)


class AdminModelStatusRequest(BaseModel):
    status: str = Field(pattern=r"^(published|retired)$")


class AdminModelCredentialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Length/content checks live in the credential store so validation errors
    # never echo a submitted secret back to the caller.
    api_key: str = ""


class AdminModelCapabilitiesRequest(BaseModel):
    """An explicit, complete administrator declaration (no extension keys)."""
    model_config = ConfigDict(extra="forbid")
    api_format: ApiFormat | None = None
    streaming: StrictBool
    tool_calls: StrictBool
    thinking: StrictBool
    native_multimodal: StrictBool
    thinking_effort: ThinkingEffort | None = None
    thinking_effort_options: list[ThinkingEffort] | None = Field(default=None, max_length=16)
    thinking_controls: dict | None = None
    reasoning_dialect: ThinkingDialect | None = None
    model_context_tokens: int | None = Field(default=None, strict=True, ge=1, le=2147483647)
    deployment_context_tokens: int | None = Field(default=None, strict=True, ge=1, le=2147483647)


class SessionUpdateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class BulkSessionDeleteRequest(BaseModel):
    session_ids: list[str] = Field(min_length=1, max_length=200)
