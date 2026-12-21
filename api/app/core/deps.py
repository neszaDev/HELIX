import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.core.security import SESSION_COOKIE, token_digest
from app.infrastructure.db import get_db
from app.modules.auth.models import AuthSession, User

IDLE_TIMEOUT = timedelta(hours=24)
SLIDE_AFTER = timedelta(minutes=5)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

Db = Annotated[AsyncSession, Depends(get_db)]


@dataclass(frozen=True, slots=True)
class AuthContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: Literal["ADMIN", "EMPLOYEE"]
    is_demo: bool
    session_id: uuid.UUID


async def current_user(request: Request, db: Db) -> AuthContext:
    """Resolve the session cookie; enforce expiry, idle timeout and CSRF on unsafe methods."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise ApiError(401, "not_authenticated", "Sign in to continue.")
    secret = request.app.state.settings.session_secret.get_secret_value()
    row = (
        await db.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(AuthSession.token_hash == token_digest(token, secret))
        )
    ).one_or_none()
    if row is None:
        raise ApiError(401, "not_authenticated", "Sign in to continue.")
    session, user = row
    now = datetime.now(UTC)
    if session.expires_at <= now or session.last_seen_at + IDLE_TIMEOUT <= now:
        await db.delete(session)
        await db.commit()
        raise ApiError(401, "session_expired", "Your session expired. Sign in again.")
    if request.method not in SAFE_METHODS:
        sent = request.headers.get("x-csrf-token", "").encode()
        if not hmac.compare_digest(sent, session.csrf_token.encode()):
            raise ApiError(403, "csrf_failed", "Refresh the page and try again.")
    if now - session.last_seen_at > SLIDE_AFTER:
        session.last_seen_at = now
        await db.commit()
    role: Literal["ADMIN", "EMPLOYEE"] = "ADMIN" if user.role == "ADMIN" else "EMPLOYEE"
    return AuthContext(user.id, user.organization_id, role, user.is_demo, session.id)


CurrentUser = Annotated[AuthContext, Depends(current_user)]


async def require_admin(ctx: CurrentUser) -> AuthContext:
    if ctx.role != "ADMIN":
        raise ApiError(403, "forbidden", "Only admins can do this.")
    return ctx


AdminUser = Annotated[AuthContext, Depends(require_admin)]
