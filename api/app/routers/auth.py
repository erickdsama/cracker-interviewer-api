from fastapi import APIRouter
from sqlalchemy import func, select

from ..deps import DB, CurrentUser
from ..errors import api_error
from ..models import User
from ..queue import PurgeUserFilesArgs, enqueue
from ..quota import minutes_status
from ..schemas import LoginIn, MinutesOut, SignupIn, TokenOut, UserOut, UserUpdate
from ..security import create_token, hash_password, verify_password
from ..session_state import now

router = APIRouter(tags=["auth"])


@router.post("/auth/signup", response_model=TokenOut, status_code=201)
def signup(body: SignupIn, db: DB):
    email = body.email.lower()
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise api_error(409, "email_taken", "An account with this email already exists")
    user = User(email=email, password_hash=hash_password(body.password), name=body.name, locale=body.locale)
    db.add(user)
    db.commit()
    return TokenOut(access_token=create_token(user.id))


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, db: DB):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise api_error(401, "bad_credentials", "Wrong email or password")
    return TokenOut(access_token=create_token(user.id))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: UserUpdate, user: CurrentUser, db: DB):
    if body.name is not None:
        user.name = body.name
    if body.locale is not None:
        user.locale = body.locale
    if body.recording_consent is not None:
        user.recording_consent_at = now() if body.recording_consent else None
    db.commit()
    return user


@router.get("/me/minutes", response_model=MinutesOut)
def my_minutes(user: CurrentUser, db: DB):
    return minutes_status(db, user)


@router.delete("/me", status_code=204)
def delete_me(user: CurrentUser, db: DB):
    """Deletes the account and everything under it. Rows cascade in the database; files are
    removed by a background job (idempotent, retried) in the same transaction."""
    enqueue(db, PurgeUserFilesArgs(user_id=str(user.id)))
    db.delete(user)
    db.commit()

