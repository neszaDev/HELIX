import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from starlette.responses import Response

_hasher = PasswordHasher()  # Argon2id with argon2-cffi's RFC 9106 low-memory defaults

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
