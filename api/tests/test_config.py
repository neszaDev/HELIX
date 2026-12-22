from app.core.config import Settings


def test_secrets_are_masked_and_spec_vars_exist() -> None:
    s = Settings(_env_file=None, session_secret="s3cret-value", groq_api_key="gsk_test_value")
    assert "s3cret-value" not in repr(s)
    assert "gsk_test_value" not in repr(s)
    assert s.session_secret.get_secret_value() == "s3cret-value"
    for name in ("database_url_direct", "ollama_base_url", "sentry_dsn", "api_docs"):
        assert hasattr(s, name)
