import uuid

from fastapi import APIRouter, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..catalog import PRESETS, STEP_TYPES, step_title
from ..config import get_settings
from ..cv_parser import detect_kind, extract_text
from ..deps import DB, CurrentUser, get_owned
from ..errors import api_error
from ..models import CvVersion, Evaluation, InterviewSession, Process, Step, User
from ..schemas import (
    CvOut,
    PresetIn,
    ProcessIn,
    ProcessOut,
    ProcessUpdate,
    StepIn,
    StepOrder,
    StepOut,
    StepUpdate,
)
from ..session_state import now
from ..storage import get_storage, user_prefix

router = APIRouter(tags=["processes"])

LIMITED_CONTEXT_CHARS = 200


def _active_cv(db: Session, process_id: uuid.UUID) -> CvVersion | None:
    return db.scalar(
        select(CvVersion)
        .where(CvVersion.process_id == process_id, CvVersion.is_active.is_(True))
        .order_by(CvVersion.created_at.desc())
    )


def _process_out(db: Session, p: Process) -> ProcessOut:
    out = ProcessOut.model_validate(p)
    out.has_cv = _active_cv(db, p.id) is not None
    return out


def _unique_name(db: Session, user: User, base: str, exclude: uuid.UUID | None = None) -> str:
    names = set(
        db.scalars(
            select(Process.name).where(
                Process.user_id == user.id, Process.deleted_at.is_(None), Process.id != exclude
            )
        )
    )
    if base not in names:
        return base
    n = 2
    while f"{base} ({n})" in names:
        n += 1
    return f"{base} ({n})"


def _default_name(body: ProcessIn | ProcessUpdate, language: str) -> str:
    role = body.role or ("Entrevista" if language == "es" else "Interview")
    return f"{role} · {body.company}" if body.company else role


@router.get("/processes", response_model=list[ProcessOut])
def list_processes(user: CurrentUser, db: DB):
    rows = db.scalars(
        select(Process)
        .where(Process.user_id == user.id, Process.deleted_at.is_(None))
        .order_by(Process.updated_at.desc())
    )
    return [_process_out(db, p) for p in rows]


@router.post("/processes", response_model=ProcessOut, status_code=201)
def create_process(body: ProcessIn, user: CurrentUser, db: DB):
    name = _unique_name(db, user, (body.name or "").strip() or _default_name(body, body.language))
    p = Process(
        user_id=user.id,
        name=name,
        company=body.company,
        role=body.role,
        level=body.level,
        language=body.language,
        jd_text=body.jd_text,
        jd_url=body.jd_url,
        limited_context=len((body.jd_text or "").strip()) < LIMITED_CONTEXT_CHARS,
    )
    db.add(p)
    db.commit()
    return _process_out(db, p)


@router.get("/processes/{process_id}", response_model=ProcessOut)
def get_process(process_id: uuid.UUID, user: CurrentUser, db: DB):
    return _process_out(db, get_owned(db, Process, process_id, user, "process"))


@router.patch("/processes/{process_id}", response_model=ProcessOut)
def update_process(process_id: uuid.UUID, body: ProcessUpdate, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    data = body.model_dump(exclude_unset=True)
    if "name" in data:
        data["name"] = _unique_name(db, user, (data["name"] or "").strip() or p.name, exclude=p.id)
    if data.get("status") == "active":
        enabled = db.scalar(
            select(func.count()).where(Step.process_id == p.id, Step.enabled.is_(True), Step.deleted_at.is_(None))
        )
        if not enabled:
            raise api_error(422, "no_steps", "Enable at least one step before activating the process")
    for k, v in data.items():
        setattr(p, k, v)
    if "jd_text" in data:
        p.limited_context = len((p.jd_text or "").strip()) < LIMITED_CONTEXT_CHARS
    db.commit()
    return _process_out(db, p)


@router.delete("/processes/{process_id}", status_code=204)
def delete_process(process_id: uuid.UUID, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    p.deleted_at = now()
    db.commit()


# --- CV ---
@router.post("/processes/{process_id}/cv", response_model=CvOut, status_code=201)
async def upload_cv(process_id: uuid.UUID, file: UploadFile, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise api_error(413, "file_too_large", f"Max {get_settings().max_upload_mb} MB")
    if not data:
        raise api_error(422, "file_empty", "The file is empty")
    kind = detect_kind(file.filename or "", file.content_type, data)
    if not kind:
        raise api_error(415, "unsupported_file", "Upload a PDF, DOCX or TXT file")
    try:
        text = extract_text(kind, data)
    except Exception:
        raise api_error(422, "unreadable_file", "The file could not be read")
    cv_id = uuid.uuid4()
    key = f"{user_prefix(user.id)}/cv/{cv_id}.{kind}"
    get_storage().put(key, data)
    db.execute(update(CvVersion).where(CvVersion.process_id == p.id).values(is_active=False))
    cv = CvVersion(
        id=cv_id, user_id=user.id, process_id=p.id, source="upload", filename=file.filename, file_key=key, text=text
    )
    db.add(cv)
    db.commit()
    return _cv_out(cv)


def _cv_out(cv: CvVersion) -> CvOut:
    out = CvOut.model_validate(cv)
    out.chars = len(cv.text)
    out.scanned = len(cv.text.strip()) == 0
    return out


@router.get("/processes/{process_id}/cv", response_model=list[CvOut])
def list_cv(process_id: uuid.UUID, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    rows = db.scalars(select(CvVersion).where(CvVersion.process_id == p.id).order_by(CvVersion.created_at.desc()))
    return [_cv_out(cv) for cv in rows]


# --- steps ---
def _steps(db: Session, process_id: uuid.UUID) -> list[Step]:
    return list(
        db.scalars(
            select(Step)
            .where(Step.process_id == process_id, Step.deleted_at.is_(None))
            .order_by(Step.position, Step.created_at)
        )
    )


def _step_out(db: Session, st: Step) -> StepOut:
    out = StepOut.model_validate(st)
    out.spoken_only = STEP_TYPES[st.type]["spoken"]
    last = db.scalar(
        select(InterviewSession)
        .where(InterviewSession.step_id == st.id)
        .order_by(InterviewSession.created_at.desc())
    )
    if last:
        out.last_session_id, out.last_session_status = last.id, last.status
        # Score of the latest valid attempt (insufficient attempts don't count).
        out.last_score = db.scalar(
            select(Evaluation.overall_score)
            .join(InterviewSession, InterviewSession.id == Evaluation.session_id)
            .where(
                InterviewSession.step_id == st.id,
                Evaluation.status == "done",
                Evaluation.insufficient.is_(False),
            )
            .order_by(Evaluation.created_at.desc())
        )
    return out


@router.get("/processes/{process_id}/steps", response_model=list[StepOut])
def list_steps(process_id: uuid.UUID, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    return [_step_out(db, st) for st in _steps(db, p.id)]


@router.post("/processes/{process_id}/steps", response_model=StepOut, status_code=201)
def add_step(process_id: uuid.UUID, body: StepIn, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    position = len(_steps(db, p.id))
    st = Step(
        user_id=user.id,
        process_id=p.id,
        type=body.type,
        title=body.title or step_title(body.type, p.language),
        duration_min=body.duration_min,
        instructions=body.instructions,
        position=position,
    )
    db.add(st)
    db.commit()
    return _step_out(db, st)


@router.post("/processes/{process_id}/steps/preset", response_model=list[StepOut])
def apply_preset(process_id: uuid.UUID, body: PresetIn, user: CurrentUser, db: DB):
    """Enables the preset's step types (creating missing ones) and disables the rest.
    Never deletes steps, so history stays attached."""
    p = get_owned(db, Process, process_id, user, "process")
    wanted = PRESETS[body.preset]
    existing = _steps(db, p.id)
    by_type: dict[str, Step] = {}
    for st in existing:
        by_type.setdefault(st.type, st)
        st.enabled = False
    position = 0
    for t in wanted:
        st = by_type.get(t)
        if not st:
            st = Step(
                user_id=user.id,
                process_id=p.id,
                type=t,
                title=step_title(t, p.language),
                duration_min=STEP_TYPES[t]["default_min"],
            )
            db.add(st)
            existing.append(st)
        st.enabled = True
        st.position = position
        position += 1
    for st in existing:
        if not st.enabled:
            st.position = position
            position += 1
    db.commit()
    return [_step_out(db, st) for st in _steps(db, p.id)]


@router.patch("/steps/{step_id}", response_model=StepOut)
def update_step(step_id: uuid.UUID, body: StepUpdate, user: CurrentUser, db: DB):
    st = get_owned(db, Step, step_id, user, "step")
    # Changes apply to new sessions only; past sessions keep their own snapshot.
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(st, k, v)
    db.commit()
    return _step_out(db, st)


@router.put("/processes/{process_id}/steps/order", response_model=list[StepOut])
def reorder_steps(process_id: uuid.UUID, body: StepOrder, user: CurrentUser, db: DB):
    p = get_owned(db, Process, process_id, user, "process")
    steps = {st.id: st for st in _steps(db, p.id)}
    if set(body.step_ids) != set(steps):
        raise api_error(422, "order_mismatch", "The order must list every step exactly once")
    for i, sid in enumerate(body.step_ids):
        steps[sid].position = i
    db.commit()
    return [_step_out(db, st) for st in _steps(db, p.id)]


@router.delete("/steps/{step_id}", status_code=204)
def delete_step(step_id: uuid.UUID, user: CurrentUser, db: DB):
    st = get_owned(db, Step, step_id, user, "step")
    active = db.scalar(
        select(func.count()).where(
            InterviewSession.step_id == st.id, InterviewSession.status.in_(("connecting", "live"))
        )
    )
    if active:
        raise api_error(409, "step_in_use", "Finish or pause the running session first")
    st.deleted_at = now()
    st.enabled = False
    db.commit()
