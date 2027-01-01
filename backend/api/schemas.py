"""Request validation schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    name: str = Field(default="", max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10, max_length=500)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=500)
    new_password: str = Field(min_length=10, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)


class PreferencesUpdate(BaseModel):
    autonomy_level: int | None = Field(default=None, ge=1, le=3)
    memory_enabled: bool | None = None
    theme: Literal["dark", "light"] | None = None


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=160)


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=160)


class ChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class FeedbackRequest(BaseModel):
    message_id: str
    score: int = Field(ge=-1, le=1)
    correction: str | None = Field(default=None, max_length=4000)
    comment: str | None = Field(default=None, max_length=1000)


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    memory_type: Literal["semantic", "preference", "procedural", "episodic", "project", "working"] = "semantic"
    tags: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = None
    retention_policy: Literal["until_deleted", "session", "30_days", "90_days"] | None = None
    expires_at: datetime | None = None


class ConsentRequest(BaseModel):
    granted: bool


class ExportRequest(BaseModel):
    passphrase: str | None = Field(default=None, min_length=8, max_length=256)


class TaskCreate(BaseModel):
    goal: str = Field(min_length=1, max_length=2000)
    steps: list[str] = Field(default_factory=list, max_length=20)


class ApprovalDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2000)


class ToolPreferenceUpdate(BaseModel):
    enabled: bool


class SkillCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=2000)
    definition: dict[str, Any]
    test_cases: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)


class SkillVersionCreate(BaseModel):
    definition: dict[str, Any]
    test_cases: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    input_schema: dict[str, Any] = Field(default_factory=dict)


class SkillAction(BaseModel):
    version: int | None = Field(default=None, ge=1)


class SkillExecute(BaseModel):
    input: Any
    version: int | None = Field(default=None, ge=1)


class RoleUpdate(BaseModel):
    role: Literal["user", "operator", "admin"]


class UserStatusUpdate(BaseModel):
    action: Literal["suspend", "restore"]
    reason: str = Field(default="", max_length=500)


class ReviewDecision(BaseModel):
    decision: Literal["approved", "rejected"]


class DatasetPrepare(BaseModel):
    name: str = Field(default="central-learning", max_length=120)
    include_seed: bool = True


class TrainRequest(BaseModel):
    dataset_version: str | None = None
    include_seed: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


class EvaluateRequest(BaseModel):
    dataset_version: str | None = None


class ModelAction(BaseModel):
    note: str = Field(default="", max_length=1000)


class SystemControlUpdate(BaseModel):
    key: str
    value: Any


class CloudAIConfigUpdate(BaseModel):
    enabled: bool | None = None
    provider: Literal["openai", "anthropic", "openrouter", "openai_compatible"] | None = None
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    web_search: bool | None = None
    api_key: str | None = Field(default=None, max_length=500)
    clear_api_key: bool = False


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    max_new_tokens: int = Field(default=40, ge=1, le=128)
    temperature: float = Field(default=0.7, ge=0.1, le=2.0)
    top_k: int = Field(default=30, ge=1, le=200)
