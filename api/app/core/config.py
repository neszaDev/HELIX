from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[3] / "env" / ".env"


class Settings(BaseSettings):
    """Runtime configuration. Names and defaults mirror docs/DEPLOYMENT.md §2."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    database_url: str = "postgresql+psycopg://helix:helix@localhost:5432/helix"
    database_url_direct: str = ""  # migrations only; empty = use database_url
    session_secret: SecretStr = SecretStr("dev-only-session-secret-change-me")
    app_origin: str = "http://localhost:3000"
    allowed_origins: str = ""
    cookie_secure: bool = False
    log_level: str = "INFO"
    api_docs: bool = False  # Swagger UI at /api/docs; development only
    sentry_dsn: SecretStr | None = None

    llm_provider: str = "fake"
    llm_model: str = ""
    llm_fallback_models: str = ""
    groq_api_key: SecretStr | None = None
    ollama_base_url: str = "http://localhost:11434"

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    models_dir: Path = Path(__file__).resolve().parents[2] / "models"
    # Measured defaults: evals/results/retrieval-v1-*.json; rule in TECHNICAL_REQUIREMENTS §9-10.
    chunk_tokens: int = 400
    chunk_overlap: int = 60
    top_k: int = 5
    similarity_threshold: float = 0.60

    agent_max_iterations: int = 6
    llm_max_output_tokens: int = 1024
    agent_max_tokens_per_run: int = 12000
    # History counts twice by the call after a search (spent input + next estimate). Sized for
    # one search and an English question up to 4000 chars: with the 12000 run budget, 1024
    # output, ~1240 system+tools and 5x400 retrieved, ~330 tokens are left. A second tool call
    # or a digit-heavy question can still hit token_budget. Lower it with the run budget.
    agent_history_tokens: int = Field(1500, ge=0)
    tool_timeout_s: int = 10
    run_timeout_s: int = 120

    quota_runs_per_day: int = 50
    demo_quota_runs_per_day: int = 20
    global_llm_calls_per_day: int = 10000
    max_upload_mb: int = 4
    max_pdf_pages: int = 200

    demo_mode: bool = True
    registration_enabled: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
