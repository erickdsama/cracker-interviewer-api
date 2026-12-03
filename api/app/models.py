"""Database schema.

Conventions (see the spec, "Lo que cuesta más si se deja para después"):
- UUID primary keys, timestamps in UTC (timestamptz).
- Every user-owned row carries user_id so authorization is always "owner only".
- Enumerated values are stored as text and validated in Python, so adding a value needs no migration.
- Soft delete (deleted_at) for rows that have history attached.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())


def owner() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str | None] = mapped_column(String(120))
    locale: Mapped[str] = mapped_column(String(5), default="es")
    plan: Mapped[str] = mapped_column(String(20), default="free")
    recording_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class Process(Base):
    __tablename__ = "processes"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = owner()
    name: Mapped[str] = mapped_column(String(160))
    company: Mapped[str | None] = mapped_column(String(160))
    role: Mapped[str | None] = mapped_column(String(160))
    level: Mapped[str] = mapped_column(String(20), default="mid")
    language: Mapped[str] = mapped_column(String(2), default="es")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    jd_text: Mapped[str | None] = mapped_column(Text)
    jd_url: Mapped[str | None] = mapped_column(String(2048))
    limited_context: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CvVersion(Base):
    __tablename__ = "cv_versions"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = owner()
    process_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("processes.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | generated
    filename: Mapped[str | None] = mapped_column(String(255))
    file_key: Mapped[str | None] = mapped_column(String(512))
    text: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = created_at()


class Step(Base):
    __tablename__ = "steps"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = owner()
    process_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("processes.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(160))
    position: Mapped[int] = mapped_column(Integer, default=0)
    duration_min: Mapped[int] = mapped_column(Integer, default=15)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    instructions: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InterviewSession(Base):
    __tablename__ = "interview_sessions"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = owner()
    process_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("processes.id", ondelete="CASCADE"), index=True)
    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("steps.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="ready", index=True)
    language: Mapped[str] = mapped_column(String(2))
    duration_min: Mapped[int] = mapped_column(Integer)
    # Snapshot of what the session ran with (step type, prompt version, model, voice) so history stays exact.
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    elapsed_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    live_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reserved_minutes: Mapped[int] = mapped_column(Integer, default=0)
    active_client_id: Mapped[str | None] = mapped_column(String(64))
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pause_reason: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class SessionEvent(Base):
    """Append-only log of everything that happens in a session (state changes, interviewer turns, client signals)."""

    __tablename__ = "session_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(40))
    # Milliseconds of active interview time when it happened (aligns with the audio timeline).
    t_ms: Mapped[int | None] = mapped_column(BigInteger)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = created_at()


class AudioChunk(Base):
    """One piece of the candidate's microphone recording. Chunks of the same segment concatenate into one file."""

    __tablename__ = "audio_chunks"
    __table_args__ = (UniqueConstraint("session_id", "segment", "seq"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True
    )
    segment: Mapped[int] = mapped_column(Integer)  # increments on every (re)connection
    seq: Mapped[int] = mapped_column(Integer)
    segment_start_ms: Mapped[int] = mapped_column(BigInteger)  # active time when the segment began
    file_key: Mapped[str] = mapped_column(String(512))
    bytes: Mapped[int] = mapped_column(Integer)
    mime: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = created_at()


class Evaluation(Base):
    __tablename__ = "evaluations"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = owner()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | failed
    prompt_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("prompt_versions.id"))
    rubric_version: Mapped[int | None] = mapped_column(Integer)
    transcript: Mapped[dict | None] = mapped_column(JSONB)
    delivery: Mapped[dict | None] = mapped_column(JSONB)
    content: Mapped[dict | None] = mapped_column(JSONB)
    overall_score: Mapped[float | None] = mapped_column(Numeric(4, 1))
    insufficient: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    disagreement: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UsageRecord(Base):
    """Metering ledger: one row per billable unit consumed, per provider. Basis for quotas and cost tracking."""

    __tablename__ = "usage_records"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = owner()
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="SET NULL"), index=True
    )
    provider: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(40))  # voice_minutes | llm_input_tokens | llm_output_tokens | transcription_minutes
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    created_at: Mapped[datetime] = created_at()


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("name", "version"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(60))
    version: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    rubric: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()


class Exercise(Base):
    """Exercise bank. Content is loaded from app/exercises/*.json at startup (upsert by slug), so the
    files in the repo are the source of truth and edits ship with the code."""

    __tablename__ = "exercises"
    id: Mapped[uuid.UUID] = uuid_pk()
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # coding | system_design
    difficulty: Mapped[str] = mapped_column(String(10))  # easy | medium | hard
    topics: Mapped[list] = mapped_column(JSONB, default=list)
    title: Mapped[dict] = mapped_column(JSONB)  # {"es": ..., "en": ...}
    statement: Mapped[dict] = mapped_column(JSONB)
    signature: Mapped[dict | None] = mapped_column(JSONB)  # coding only
    compare: Mapped[str] = mapped_column(String(20), default="exact")
    tests: Mapped[list] = mapped_column(JSONB, default=list)  # [{args, expected, hidden}]
    reference: Mapped[dict] = mapped_column(JSONB, default=dict)  # never sent to the browser
    focus: Mapped[list] = mapped_column(JSONB, default=list)  # system design: what to probe
    follow_ups: Mapped[dict] = mapped_column(JSONB, default=dict)
    source: Mapped[str] = mapped_column(String(80))
    license: Mapped[str] = mapped_column(String(40))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class CompanyProfile(Base):
    """What a company tends to ask: topic weights and difficulty mix, aggregated from public
    frequency lists. Used only as a selection signal; no third-party problem text is stored."""

    __tablename__ = "company_profiles"
    key: Mapped[str] = mapped_column(String(160), primary_key=True)  # normalized company name
    name: Mapped[str] = mapped_column(String(160))
    topics: Mapped[dict] = mapped_column(JSONB, default=dict)  # {"Array": 0.21, ...} sums to 1
    difficulty: Mapped[dict] = mapped_column(JSONB, default=dict)  # {"easy": 0.2, "medium": 0.6, "hard": 0.2}
    source: Mapped[str] = mapped_column(String(200))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SessionWorkspace(Base):
    """The candidate's latest code or diagram for a session, plus the last test run."""

    __tablename__ = "session_workspaces"
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = owner()
    language: Mapped[str | None] = mapped_column(String(20))
    code: Mapped[str | None] = mapped_column(Text)
    board: Mapped[dict | None] = mapped_column(JSONB)
    board_text: Mapped[str | None] = mapped_column(Text)
    last_run: Mapped[dict | None] = mapped_column(JSONB)
    runs: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
