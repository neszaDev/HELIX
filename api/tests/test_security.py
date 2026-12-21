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
