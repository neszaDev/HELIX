import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.seed import DEMO_DOMAIN
from app.core.deps import IDLE_TIMEOUT, AuthContext
from app.core.errors import ApiError
from app.core.ratelimit import hit
from app.core.security import (
    DUMMY_HASH,
    SESSION_MAX_AGE,
    hash_password_async,
    new_csrf_token,
    new_session_token,
    token_digest,
    verify_password_async,
)
from app.modules.auth.models import AuthSession, Organization, User
from app.modules.auth.schemas import (
    LoginIn,
    MeOut,
    OrganizationOut,
    PasswordIn,
    ProfileIn,
    RegisterIn,
    UserOut,
)

LOGIN_LIMIT = 5
LOGIN_WINDOW = timedelta(minutes=15)


EMAIL_TAKEN = "An account with this email already exists."


async def register(db: AsyncSession, data: RegisterIn) -> User:
    if data.email.endswith("@" + DEMO_DOMAIN):
        raise ApiError(409, "email_taken", EMAIL_TAKEN)
    org = Organization(name=data.organization_name)
    db.add(org)
    await db.flush()
    user = User(
        organization_id=org.id,
        email=data.email,
        full_name=data.full_name,
        password_hash=await hash_password_async(data.password),
        role="ADMIN",
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ApiError(409, "email_taken", EMAIL_TAKEN) from None
    return user


async def authenticate(db: AsyncSession, data: LoginIn) -> User:
    # Keyed on a digest so counters never hold raw emails and fit the 80-char scope.
    await hit(
        db, "login:" + hashlib.sha256(data.email.encode()).hexdigest(), LOGIN_WINDOW, LOGIN_LIMIT
    )
    user = await db.scalar(select(User).where(User.email == data.email))
    stored = user.password_hash if user else DUMMY_HASH
    valid = await verify_password_async(stored, data.password)
    # Demo users sign in only through POST /auth/demo.
    if not valid or user is None or user.is_demo:
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")
    return user


async def start_session(
    db: AsyncSession, user: User, secret: str, replaces: str | None = None
) -> tuple[str, str]:
    """Persist a new session and return (token, csrf) for the cookies; commits.

    Also drops expired rows and the session whose token the browser is replacing.
    """
    now = datetime.now(UTC)
    stale = or_(AuthSession.expires_at <= now, AuthSession.last_seen_at <= now - IDLE_TIMEOUT)
    if replaces:
        stale = or_(stale, AuthSession.token_hash == token_digest(replaces, secret))
    await db.execute(delete(AuthSession).where(stale))
    token, csrf = new_session_token(), new_csrf_token()
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=token_digest(token, secret),
            csrf_token=csrf,
            expires_at=now + timedelta(seconds=SESSION_MAX_AGE),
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


def _not_demo(ctx: AuthContext) -> None:
    if ctx.is_demo:
        raise ApiError(403, "demo_restricted", "The demo account can't be changed.")


async def update_profile(db: AsyncSession, ctx: AuthContext, data: ProfileIn) -> MeOut:
    _not_demo(ctx)
    user = await db.get(User, ctx.user_id)
    assert user is not None
    user.full_name = data.full_name
    await db.commit()
    return await me(db, ctx.user_id)


async def change_password(db: AsyncSession, ctx: AuthContext, data: PasswordIn) -> None:
    """Set a new password and end every other session of the user; this one stays signed in."""
    _not_demo(ctx)
    user = await db.get(User, ctx.user_id)
    assert user is not None
    if not await verify_password_async(user.password_hash, data.current_password):
        raise ApiError(400, "invalid_password", "The current password is incorrect.")
    user.password_hash = await hash_password_async(data.new_password)
    await db.execute(
        delete(AuthSession).where(
            AuthSession.user_id == ctx.user_id, AuthSession.id != ctx.session_id
        )
    )
    await db.commit()
