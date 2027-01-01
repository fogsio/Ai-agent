"""Persistent data model. Private content is stored encrypted in binary columns."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from backend.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"
    id = Column(String(36), primary_key=True, default=new_id)
    email = Column(String(320), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False, default="")
    password_hash = Column(String(255), nullable=True)
    role = Column(String(20), nullable=False, default="user")  # user | operator | admin
    status = Column(String(30), nullable=False, default="active")  # active | suspended | pending_deletion
    email_verified = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    last_login_at = Column(DateTime, nullable=True)
    deletion_requested_at = Column(DateTime, nullable=True)
    preferences = Column(JSON, nullable=False, default=dict)


class AuthIdentity(Base):
    __tablename__ = "authentication_identities"
    __table_args__ = (UniqueConstraint("provider", "provider_subject", name="uq_identity_provider_subject"),)
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(30), nullable=False)
    provider_subject = Column(String(255), nullable=False)
    email = Column(String(320), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Session(Base):
    __tablename__ = "sessions"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    csrf_token = Column(String(128), nullable=False)
    auth_method = Column(String(30), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    last_seen_at = Column(DateTime, nullable=False, default=utcnow)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(255), nullable=True)


class AuthenticationEvent(Base):
    __tablename__ = "authentication_events"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    session_ref = Column(String(36), nullable=True, index=True)
    event_type = Column(String(40), nullable=False, index=True)
    timestamp = Column(DateTime, nullable=False, default=utcnow, index=True)
    method = Column(String(30), nullable=True)
    success = Column(Boolean, nullable=False, default=True)
    duration_seconds = Column(Integer, nullable=True)
    app_version = Column(String(30), nullable=True)
    device_category = Column(String(30), nullable=True)
    identifier_hash = Column(String(64), nullable=True, index=True)
    details = Column("metadata", JSON, nullable=False, default=dict)


class UserActivityEvent(Base):
    __tablename__ = "user_activity_events"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String(50), nullable=False, index=True)
    timestamp = Column(DateTime, nullable=False, default=utcnow, index=True)
    details = Column("metadata", JSON, nullable=False, default=dict)


class VerificationToken(Base):
    __tablename__ = "verification_tokens"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = Column(String(30), nullable=False)  # verify_email | reset_password
    token_hash = Column(String(64), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title_enc = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    model_version = Column(String(50), nullable=True)
    feedback = Column(Integer, nullable=True)
    learning_consent = Column(Boolean, nullable=False, default=False)
    outcome = Column(String(30), nullable=True)
    archived = Column(Boolean, nullable=False, default=False)
    messages = relationship("Message", back_populates="conversation", cascade="all, delete-orphan", passive_deletes=True)


class Message(Base):
    __tablename__ = "messages"
    id = Column(String(36), primary_key=True, default=new_id)
    conversation_id = Column(String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # user | assistant | system
    content_enc = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    model_version = Column(String(50), nullable=True)
    details = Column("metadata", JSON, nullable=False, default=dict)
    conversation = relationship("Conversation", back_populates="messages")


class Feedback(Base):
    __tablename__ = "feedback"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = Column(String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    message_id = Column(String(36), ForeignKey("messages.id", ondelete="CASCADE"), nullable=True)
    score = Column(Integer, nullable=False)  # +1 or -1
    correction_enc = Column(LargeBinary, nullable=True)
    comment = Column(String(1000), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class LearningConsent(Base):
    __tablename__ = "learning_consents"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    granted = Column(Boolean, nullable=False, default=False)
    policy_version = Column(String(20), nullable=False, default="1.0")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class LearningRecord(Base):
    __tablename__ = "learning_records"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    pseudonym = Column(String(40), nullable=False, index=True)
    source_conversation_ref = Column(String(36), nullable=True)
    source_message_ref = Column(String(36), nullable=True)
    input_enc = Column(LargeBinary, nullable=False)
    original_response_enc = Column(LargeBinary, nullable=False)
    correction_enc = Column(LargeBinary, nullable=True)
    feedback_score = Column(Integer, nullable=True)
    expected_output_enc = Column(LargeBinary, nullable=True)
    category = Column(String(50), nullable=False, default="general")
    confidence = Column(Float, nullable=False, default=0.5)
    verification_status = Column(String(30), nullable=False, default="unverified")
    consent_status = Column(String(30), nullable=False, default="granted")
    review_status = Column(String(30), nullable=False, default="pending", index=True)
    quality_score = Column(Float, nullable=False, default=0.5)
    sensitive_removed = Column(Boolean, nullable=False, default=True)
    dedupe_hash = Column(String(64), nullable=True, index=True)
    dataset_version = Column(String(50), nullable=True)
    model_version = Column(String(50), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class Memory(Base):
    __tablename__ = "memories"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    scope = Column(String(20), nullable=False, default="user")  # user | global
    memory_type = Column(String(30), nullable=False, default="semantic", index=True)
    content_enc = Column(LargeBinary, nullable=False)
    source = Column(String(80), nullable=False, default="user")
    confidence = Column(Float, nullable=False, default=0.8)
    verification_status = Column(String(30), nullable=False, default="user_provided")
    consent_status = Column(String(30), nullable=False, default="granted")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow)
    expires_at = Column(DateTime, nullable=True)
    related_ids = Column(JSON, nullable=False, default=list)
    version = Column(Integer, nullable=False, default=1)
    retention_policy = Column(String(30), nullable=False, default="until_deleted")
    tags = Column(JSON, nullable=False, default=list)
    last_accessed_at = Column(DateTime, nullable=True)


class MemoryVersion(Base):
    __tablename__ = "memory_versions"
    id = Column(String(36), primary_key=True, default=new_id)
    memory_id = Column(String(36), ForeignKey("memories.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    content_enc = Column(LargeBinary, nullable=False)
    changed_at = Column(DateTime, nullable=False, default=utcnow)
    change_reason = Column(String(100), nullable=False, default="edit")


class KnowledgeRecord(Base):
    __tablename__ = "knowledge_records"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    scope = Column(String(20), nullable=False, default="global")
    content_enc = Column(LargeBinary, nullable=False)
    category = Column(String(40), nullable=False, default="verified_fact")
    verification_status = Column(String(30), nullable=False, default="verified")
    confidence = Column(Float, nullable=False, default=0.9)
    source = Column(String(100), nullable=False, default="seed")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Dataset(Base):
    __tablename__ = "datasets"
    id = Column(String(36), primary_key=True, default=new_id)
    name = Column(String(120), nullable=False)
    version = Column(String(50), nullable=False, unique=True, index=True)
    description = Column(Text, nullable=False, default="")
    source = Column(String(200), nullable=False, default="")
    license = Column(String(100), nullable=False, default="project-authored")
    size = Column(Integer, nullable=False, default=0)
    train_count = Column(Integer, nullable=False, default=0)
    validation_count = Column(Integer, nullable=False, default=0)
    test_count = Column(Integer, nullable=False, default=0)
    status = Column(String(30), nullable=False, default="ready")
    checksum = Column(String(64), nullable=True)
    created_by = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    details = Column("metadata", JSON, nullable=False, default=dict)


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"
    id = Column(String(36), primary_key=True, default=new_id)
    dataset_id = Column(String(36), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(50), nullable=False)
    train_count = Column(Integer, nullable=False, default=0)
    validation_count = Column(Integer, nullable=False, default=0)
    test_count = Column(Integer, nullable=False, default=0)
    checksum = Column(String(64), nullable=True)
    notes = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class DatasetExample(Base):
    __tablename__ = "dataset_examples"
    id = Column(String(36), primary_key=True, default=new_id)
    dataset_id = Column(String(36), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    learning_record_id = Column(String(36), ForeignKey("learning_records.id", ondelete="SET NULL"), nullable=True, index=True)
    split = Column(String(20), nullable=False)  # train | validation | test
    input_enc = Column(LargeBinary, nullable=False)
    output_enc = Column(LargeBinary, nullable=False)
    source_group = Column(String(80), nullable=False)
    provenance = Column(String(200), nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    active = Column(Boolean, nullable=False, default=True)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id = Column(String(36), primary_key=True, default=new_id)
    version = Column(String(50), unique=True, nullable=False, index=True)
    architecture = Column(String(80), nullable=False, default="tiny_transformer")
    architecture_config = Column(JSON, nullable=False, default=dict)
    param_count = Column(Integer, nullable=False, default=0)
    dataset_version = Column(String(50), nullable=True)
    training_config = Column(JSON, nullable=False, default=dict)
    training_date = Column(DateTime, nullable=True)
    evaluation_results = Column(JSON, nullable=False, default=dict)
    approval_status = Column(String(30), nullable=False, default="pending")
    deployment_status = Column(String(30), nullable=False, default="candidate")
    parent_version = Column(String(50), nullable=True)
    checkpoint_location = Column(String(500), nullable=True)
    active = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ModelCheckpoint(Base):
    __tablename__ = "model_checkpoints"
    id = Column(String(36), primary_key=True, default=new_id)
    model_version_id = Column(String(36), ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    path = Column(String(500), nullable=False)
    step = Column(Integer, nullable=False, default=0)
    val_loss = Column(Float, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class TrainingRun(Base):
    __tablename__ = "training_runs"
    id = Column(String(36), primary_key=True, default=new_id)
    model_version_id = Column(String(36), ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True, index=True)
    job_id = Column(String(36), nullable=True, index=True)
    status = Column(String(30), nullable=False, default="queued", index=True)
    config = Column(JSON, nullable=False, default=dict)
    metrics = Column(JSON, nullable=False, default=dict)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    error = Column(Text, nullable=True)
    created_by = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    id = Column(String(36), primary_key=True, default=new_id)
    model_version_id = Column(String(36), ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_version = Column(String(50), nullable=True)
    metrics = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Task(Base):
    __tablename__ = "tasks"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id = Column(String(36), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    goal_enc = Column(LargeBinary, nullable=False)
    plan = Column(JSON, nullable=False, default=dict)
    status = Column(String(30), nullable=False, default="pending", index=True)
    progress = Column(Float, nullable=False, default=0.0)
    result_enc = Column(LargeBinary, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class TaskEvent(Base):
    __tablename__ = "task_events"
    id = Column(String(36), primary_key=True, default=new_id)
    task_id = Column(String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String(40), nullable=False)
    detail = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ToolRegistry(Base):
    __tablename__ = "tool_registry"
    id = Column(String(36), primary_key=True, default=new_id)
    name = Column(String(60), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=False)
    version = Column(String(20), nullable=False, default="1.0.0")
    input_schema = Column(JSON, nullable=False, default=dict)
    output_schema = Column(JSON, nullable=False, default=dict)
    required_permissions = Column(JSON, nullable=False, default=list)
    risk = Column(String(20), nullable=False, default="low")  # low | medium | high
    timeout_seconds = Column(Integer, nullable=False, default=10)
    retry_policy = Column(JSON, nullable=False, default=dict)
    resource_limits = Column(JSON, nullable=False, default=dict)
    side_effects = Column(Text, nullable=False, default="none")
    requires_approval = Column(Boolean, nullable=False, default=False)
    enabled = Column(Boolean, nullable=False, default=True)
    builtin = Column(Boolean, nullable=False, default=True)
    implementation = Column(String(120), nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class UserToolPreference(Base):
    __tablename__ = "user_tool_preferences"
    __table_args__ = (UniqueConstraint("user_id", "tool_name", name="uq_user_tool"),)
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tool_name = Column(String(60), nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True, index=True)
    tool_name = Column(String(60), nullable=False, index=True)
    arguments_enc = Column(LargeBinary, nullable=True)
    result_enc = Column(LargeBinary, nullable=True)
    status = Column(String(30), nullable=False, default="pending")
    error = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    requires_approval = Column(Boolean, nullable=False, default=False)
    approval_id = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Skill(Base):
    __tablename__ = "skills"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)  # null = shared builtin
    name = Column(String(100), nullable=False, index=True)
    description = Column(Text, nullable=False, default="")
    current_version = Column(Integer, nullable=False, default=1)
    enabled = Column(Boolean, nullable=False, default=False)
    approved = Column(Boolean, nullable=False, default=False)
    created_by = Column(String(36), nullable=True)
    source_experience = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utcnow)


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version", name="uq_skill_version"),)
    id = Column(String(36), primary_key=True, default=new_id)
    skill_id = Column(String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    definition = Column(JSON, nullable=False, default=dict)
    test_cases = Column(JSON, nullable=False, default=list)
    test_results = Column(JSON, nullable=False, default=dict)
    input_schema = Column(JSON, nullable=False, default=dict)
    output_schema = Column(JSON, nullable=False, default=dict)
    required_permissions = Column(JSON, nullable=False, default=list)
    failure_strategy = Column(String(100), nullable=False, default="stop")
    metrics = Column(JSON, nullable=False, default=dict)
    active = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(String(36), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True)
    tool_call_id = Column(String(36), nullable=True)
    target_type = Column(String(40), nullable=False)  # tool | model_promotion | experiment_promotion | improvement
    target_id = Column(String(36), nullable=True)
    action = Column(String(120), nullable=False)
    reason = Column(Text, nullable=False, default="")
    permissions = Column(JSON, nullable=False, default=list)
    expected_side_effects = Column(Text, nullable=False, default="")
    risk = Column(String(20), nullable=False, default="medium")
    status = Column(String(30), nullable=False, default="pending", index=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    expires_at = Column(DateTime, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decided_by = Column(String(36), nullable=True)
    decision_note = Column(Text, nullable=True)


class PermissionGrant(Base):
    __tablename__ = "permission_grants"
    __table_args__ = (UniqueConstraint("user_id", "permission", name="uq_user_permission"),)
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    permission = Column(String(80), nullable=False)
    granted = Column(Boolean, nullable=False, default=True)
    scope = Column(String(120), nullable=False, default="user")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    created_by = Column(String(36), nullable=True)


class ImprovementProposal(Base):
    __tablename__ = "improvement_proposals"
    id = Column(String(36), primary_key=True, default=new_id)
    title = Column(String(200), nullable=False)
    weakness = Column(Text, nullable=False)
    evidence = Column(JSON, nullable=False, default=dict)
    proposed_change = Column(Text, nullable=False)
    evaluation_criteria = Column(JSON, nullable=False, default=dict)
    status = Column(String(30), nullable=False, default="proposed", index=True)
    experiment_id = Column(String(36), nullable=True)
    created_by = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Experiment(Base):
    __tablename__ = "experiments"
    id = Column(String(36), primary_key=True, default=new_id)
    proposal_id = Column(String(36), ForeignKey("improvement_proposals.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(200), nullable=False)
    baseline_model_id = Column(String(36), nullable=True)
    candidate_model_id = Column(String(36), nullable=True)
    candidate_version = Column(String(50), nullable=True)
    metrics = Column(JSON, nullable=False, default=dict)
    report = Column(Text, nullable=False, default="")
    status = Column(String(30), nullable=False, default="completed", index=True)
    sandbox_path = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(String(36), primary_key=True, default=new_id)
    actor_id = Column(String(36), nullable=True, index=True)
    action = Column(String(100), nullable=False, index=True)
    target_type = Column(String(50), nullable=False, default="")
    target_id = Column(String(36), nullable=True)
    details = Column("metadata", JSON, nullable=False, default=dict)
    ip_address = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class DataExport(Base):
    __tablename__ = "data_exports"
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(200), nullable=False)
    path = Column(String(500), nullable=False)
    encryption_mode = Column(String(20), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    expires_at = Column(DateTime, nullable=False)
    downloaded_at = Column(DateTime, nullable=True)


class ExperienceRecord(Base):
    __tablename__ = "experience_records"
    __table_args__ = (UniqueConstraint("user_id", "context", "strategy", name="uq_experience"),)
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    context = Column(String(80), nullable=False)
    strategy = Column(String(80), nullable=False)
    alpha = Column(Float, nullable=False, default=1.0)
    beta = Column(Float, nullable=False, default=1.0)
    trials = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    id = Column(String(36), primary_key=True, default=new_id)
    type = Column(String(60), nullable=False, index=True)
    payload = Column(JSON, nullable=False, default=dict)
    status = Column(String(30), nullable=False, default="queued", index=True)
    progress = Column(Float, nullable=False, default=0.0)
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=3)
    error = Column(Text, nullable=True)
    result = Column(JSON, nullable=False, default=dict)
    created_by = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    run_after = Column(DateTime, nullable=True)
    timeout_seconds = Column(Integer, nullable=False, default=900)
    cancel_requested = Column(Boolean, nullable=False, default=False)


class SystemControl(Base):
    __tablename__ = "system_controls"
    key = Column(String(80), primary_key=True)
    value = Column(JSON, nullable=False, default=dict)
    updated_at = Column(DateTime, nullable=False, default=utcnow)
    updated_by = Column(String(36), nullable=True)


Index("ix_messages_conversation_created", Message.conversation_id, Message.created_at)
Index("ix_learning_review_created", LearningRecord.review_status, LearningRecord.created_at)
Index("ix_auth_events_type_time", AuthenticationEvent.event_type, AuthenticationEvent.timestamp)
