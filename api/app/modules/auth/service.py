import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.errors import ApiError
from app.core.ratelimit import hit
from app.core.security import (
    DUMMY_HASH,
    SESSION_MAX_AGE,
    hash_password,
    new_csrf_token,
    new_session_token,
    token_digest,
    verify_password,
)
from app.modules.auth.models import AuthSession, Organization, User
from app.modules.auth.schemas import LoginIn, MeOut, OrganizationOut, RegisterIn, UserOut

LOGIN_LIMIT = 5
LOGIN_WINDOW = timedelta(minutes=15)


async def register(db: AsyncSession, data: RegisterIn) -> User:
    org = Organization(name=data.organization_name)
    db.add(org)
    await db.flush()
    user = User(
        organization_id=org.id,
        email=data.email,
        full_name=data.full_name,
        password_hash=await run_in_threadpool(hash_password, data.password),
        role="ADMIN",
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ApiError(409, "email_taken", "An account with this email already exists.") from None
    return user


async def authenticate(db: AsyncSession, data: LoginIn) -> User:
    # Keyed on a digest so counters never hold raw emails and fit the 80-char scope.
    await hit(
        db, "login:" + hashlib.sha256(data.email.encode()).hexdigest(), LOGIN_WINDOW, LOGIN_LIMIT
    )
    user = await db.scalar(select(User).where(User.email == data.email))
    stored = user.password_hash if user else DUMMY_HASH
    valid = await run_in_threadpool(verify_password, stored, data.password)
    # Demo users sign in only through POST /auth/demo.
    if not valid or user is None or user.is_demo:
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")
    return user


async def start_session(db: AsyncSession, user: User, secret: str) -> tuple[str, str]:
    """Persist a new session and return (token, csrf) for the cookies; commits."""
    token, csrf = new_session_token(), new_csrf_token()
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=token_digest(token, secret),
            csrf_token=csrf,
            expires_at=datetime.now(UTC) + timedelta(seconds=SESSION_MAX_AGE),
        )
    )
    await db.commit()
    return token, csrf


async def end_session(db: AsyncSession, session_id: uuid.UUID) -> None:
    session = await db.get(AuthSession, session_id)
    if session is not None:
        await db.delete(session)
        await db.commit()


async def me(db: AsyncSession, user_id: uuid.UUID) -> MeOut:
    user, org = (
        await db.execute(
            select(User, Organization)
            .join(Organization, Organization.id == User.organization_id)
            .where(User.id == user_id)
        )
    ).one()
    return MeOut(
        user=UserOut.model_validate(user, from_attributes=True),
        organization=OrganizationOut.model_validate(org, from_attributes=True),
    )
