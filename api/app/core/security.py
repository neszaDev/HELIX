import hashlib
import hmac
import secrets
import threading
from collections.abc import Callable

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

# Argon2id at OWASP's 19 MiB / t=2 / p=1 so a login flood cannot exhaust a 512 MB instance.
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
HASH_CONCURRENCY = 2
_hash_slots = threading.BoundedSemaphore(HASH_CONCURRENCY)

MIN_PASSWORD_LENGTH = 12
# shortcut: tiny denylist of common long passwords;
# swap for a breached-password list if real users arrive
_COMMON = frozenset(
    {
        "password1234",
        "password12345",
        "123456789012",
        "qwertyuiop12",
        "iloveyou1234",
        "letmein12345",
        "welcome12345",
        "adminadmin12",
        "changeme1234",
        "passwordpassword",
    }
)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _capped[T](fn: Callable[..., T], *args: str) -> T:
    with _hash_slots:
        return fn(*args)


async def hash_password_async(password: str) -> str:
    """hash_password off the event loop, at most HASH_CONCURRENCY at once."""
    return await run_in_threadpool(_capped, hash_password, password)


async def verify_password_async(password_hash: str, password: str) -> bool:
    return await run_in_threadpool(_capped, verify_password, password_hash, password)


# Verified against for unknown emails so a miss costs the same time as a wrong password.
DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def validate_new_password(password: str) -> str | None:
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if password.lower() in _COMMON:
        return "This password is too common."
    return None


def new_session_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits


def token_digest(token: str, secret: str) -> str:
    return hmac.new(secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


SESSION_COOKIE = "helix_session"
CSRF_COOKIE = "helix_csrf"
SESSION_MAX_AGE = 7 * 24 * 3600


def set_session_cookies(response: Response, token: str, csrf: str, secure: bool) -> None:
    common = {"max_age": SESSION_MAX_AGE, "path": "/", "samesite": "lax", "secure": secure}
    response.set_cookie(SESSION_COOKIE, token, httponly=True, **common)  # type: ignore[arg-type]
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, **common)  # type: ignore[arg-type]


def clear_session_cookies(response: Response, secure: bool) -> None:
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(
            name, path="/", samesite="lax", secure=secure, httponly=name == SESSION_COOKIE
        )
