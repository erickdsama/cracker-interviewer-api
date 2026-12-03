import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Language = Literal["es", "en"]
Level = Literal["junior", "mid", "senior", "staff", "principal", "manager"]
StepType = Literal[
    "screening", "behavioral", "technical_discussion", "coding", "system_design", "infra", "negotiation", "custom"
]
Duration = Literal[5, 15, 30]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth ---
class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str | None = Field(default=None, max_length=120)
    locale: Language = "es"


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(ORM):
    id: uuid.UUID
    email: str
    name: str | None
    locale: str
    plan: str
    recording_consent_at: datetime | None


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    locale: Language | None = None
    recording_consent: bool | None = None


class MinutesOut(BaseModel):
    quota: int
    used: float
    reserved: int
    available: int


# --- processes ---
class ProcessIn(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    company: str | None = Field(default=None, max_length=160)
    role: str | None = Field(default=None, max_length=160)
    level: Level = "mid"
    language: Language = "es"
    jd_text: str | None = Field(default=None, max_length=30000)
    jd_url: str | None = Field(default=None, max_length=2048)


class ProcessUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    company: str | None = Field(default=None, max_length=160)
    role: str | None = Field(default=None, max_length=160)
    level: Level | None = None
    language: Language | None = None
    jd_text: str | None = Field(default=None, max_length=30000)
    jd_url: str | None = Field(default=None, max_length=2048)
    status: Literal["draft", "active", "archived"] | None = None


class CvOut(ORM):
    id: uuid.UUID
    filename: str | None
    source: str
    is_active: bool
    created_at: datetime
    chars: int = 0
    scanned: bool = False


class ProcessOut(ORM):
    id: uuid.UUID
    name: str
    company: str | None
    role: str | None
    level: str
    language: str
    status: str
    jd_text: str | None
    jd_url: str | None
    limited_context: bool
    created_at: datetime
    updated_at: datetime
    has_cv: bool = False


# --- steps ---
class StepIn(BaseModel):
    type: StepType
    title: str | None = Field(default=None, max_length=160)
    duration_min: Duration = 15
    instructions: str | None = Field(default=None, max_length=2000)


class StepUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    duration_min: Duration | None = None
    enabled: bool | None = None
    instructions: str | None = Field(default=None, max_length=2000)


class StepOrder(BaseModel):
    step_ids: list[uuid.UUID]


class PresetIn(BaseModel):
    preset: Literal["full", "technical_only", "spoken_only"]


class StepOut(ORM):
    id: uuid.UUID
    process_id: uuid.UUID
    type: str
    title: str
    position: int
    duration_min: int
    enabled: bool
    instructions: str | None
    spoken_only: bool = True
    last_session_id: uuid.UUID | None = None
    last_session_status: str | None = None
    last_score: float | None = None


# --- sessions ---
class SessionOut(ORM):
    id: uuid.UUID
    process_id: uuid.UUID
    step_id: uuid.UUID
    status: str
    language: str
    duration_min: int
    elapsed_ms: int
    remaining_ms: int
    pause_reason: str | None
    started_at: datetime | None
    ended_at: datetime | None
    created_at: datetime
    step_type: str
    step_title: str
    provider: str | None = None
    workspace: str | None = None  # editor | board | None (spoken only)
    exercise_id: str | None = None


class StartIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=64)
    take_over: bool = False


class VoiceCredentialOut(BaseModel):
    provider: str
    model: str
    voice: str
    token: str
    expires_at: datetime
    connect_url: str
    # The fake provider needs the script; the real provider already has the instructions server-side.
    script: list[str] | None = None


class StartOut(BaseModel):
    session: SessionOut
    credential: VoiceCredentialOut
    segment: int


class ClientIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=64)


class PauseIn(ClientIn):
    reason: Literal["user", "network", "silence", "audio_lost", "device", "hidden"] = "user"


class HeartbeatOut(BaseModel):
    status: str
    elapsed_ms: int
    remaining_ms: int
    should_wrap_up: bool
    should_finish: bool


class EventIn(BaseModel):
    type: Literal[
        "interviewer_turn",
        "candidate_speech_started",
        "candidate_speech_stopped",
        "hint_requested",
        "repeat_requested",
        "device_changed",
        "reconnecting",
        "reconnected",
        "time_warning",
        "time_over",
        "provider_error",
        "note",
    ]
    t_ms: int | None = Field(default=None, ge=0)
    payload: dict = Field(default_factory=dict)


class EventsIn(ClientIn):
    events: list[EventIn] = Field(max_length=200)


class EvaluationOut(ORM):
    id: uuid.UUID
    session_id: uuid.UUID
    status: str
    insufficient: bool
    overall_score: float | None
    content: dict | None
    delivery: dict | None
    transcript: dict | None
    error: str | None
    rubric_version: int | None
    created_at: datetime
    updated_at: datetime


class DisagreeIn(BaseModel):
    comment: str = Field(min_length=1, max_length=4000)


# --- exercises and workspace ---
class ExampleOut(BaseModel):
    args: list
    expected: object


class ExerciseOut(BaseModel):
    id: uuid.UUID
    slug: str
    kind: str
    difficulty: str
    topics: list[str]
    title: str
    statement: str
    examples: list[ExampleOut] = []
    hidden_tests: int = 0
    starter: dict[str, str] = {}
    signature: dict | None = None


class WorkspaceIn(ClientIn):
    language: Literal["python", "javascript", "typescript", "java", "go"] | None = None
    code: str | None = Field(default=None, max_length=100_000)
    board: dict | None = None
    board_text: str | None = Field(default=None, max_length=20_000)


class TestResultOut(BaseModel):
    index: int
    passed: bool
    hidden: bool = False
    args: list | None = None
    expected: object | None = None
    got: object | None = None
    error: str | None = None


class RunOut(BaseModel):
    status: str  # passed | failed | compile_error | runtime_error | timeout
    passed: int
    total: int
    tests: list[TestResultOut]
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0


class WorkspaceOut(BaseModel):
    language: str | None = None
    code: str | None = None
    board: dict | None = None
    last_run: RunOut | None = None
    runs: int = 0


class RunIn(ClientIn):
    language: Literal["python", "javascript", "typescript", "java", "go"]
    code: str = Field(max_length=100_000)
