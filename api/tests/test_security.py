import anyio
import pytest

from app.core.security import (
    hash_password,
    new_csrf_token,
    new_session_token,
    token_digest,
    validate_new_password,
    verify_password,
)


def test_hash_roundtrip_argon2id() -> None:
    h = hash_password("correct horse battery")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "correct horse battery")


def test_verify_wrong_password_false() -> None:
    h = hash_password("correct horse battery")
    assert verify_password(h, "wrong horse battery") is False
    assert verify_password("not-a-hash", "anything") is False


def test_validate_new_password_rejects_short_and_common() -> None:
    assert validate_new_password("short") is not None
    assert validate_new_password("password1234") is not None
    assert validate_new_password("PASSWORD1234") is not None
    assert validate_new_password("a perfectly fine passphrase") is None


def test_token_digest_is_hmac_hex64_and_secret_dependent() -> None:
    token = new_session_token()
    assert len(token) >= 43
    d = token_digest(token, "secret-a")
    assert len(d) == 64 and all(c in "0123456789abcdef" for c in d)
    assert d == token_digest(token, "secret-a")
    assert d != token_digest(token, "secret-b")


def test_csrf_token_length_43() -> None:
    assert len(new_csrf_token()) == 43
    assert new_csrf_token() != new_csrf_token()


def test_argon2_uses_owasp_parameters() -> None:
    assert "$m=19456,t=2,p=1$" in hash_password("correct horse battery")


@pytest.mark.anyio
async def test_password_hashing_concurrency_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    from app.core import security

    lock, active, peak = threading.Lock(), [0], [0]

    def slow(_hash: str, _pw: str) -> bool:
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return True

    monkeypatch.setattr(security, "verify_password", slow)
    async with anyio.create_task_group() as tg:
        for _ in range(8):
            tg.start_soon(security.verify_password_async, "h", "p")
    assert peak[0] == security.HASH_CONCURRENCY
