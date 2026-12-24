"""Builds the free chat models. Only groq, ollama and fake exist: a paid fallback is impossible."""

from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel

from app.core.config import Settings
from app.infrastructure.llm.fake import FakeChatModel

PROVIDERS = ("groq", "ollama", "fake")


@dataclass(frozen=True, slots=True)
class ModelSlot:
    provider: str
    model: str
    chat: BaseChatModel


def _names(settings: Settings) -> list[str]:
    names = [settings.llm_model, *settings.llm_fallback_models.split(",")]
    names = [n.strip() for n in names if n.strip()]
    if not names:
        raise ValueError("LLM_MODEL is required for this provider")
    return names


def build_slots(settings: Settings) -> list[ModelSlot]:
    """The primary model then same-provider fallbacks, in rotation order."""
    # temperature, reasoning and retries shape eval verdicts: change one, bump evaluations/judge.py
    # JUDGE_VERSION (tests/test_judge_cache.py pins them).
    provider = settings.llm_provider
    if provider == "fake":
        return [ModelSlot("fake", "fake", FakeChatModel())]
    if provider == "groq":
        from langchain_groq import ChatGroq

        if settings.groq_api_key is None:
            raise ValueError("GROQ_API_KEY is required for LLM_PROVIDER=groq")
        return [
            ModelSlot(
                "groq",
                name,
                ChatGroq(
                    model_name=name,
                    groq_api_key=settings.groq_api_key,
                    temperature=0,
                    max_tokens=settings.llm_max_output_tokens,
                    max_retries=0,  # a 429 rotates the model instead of retrying it
                    request_timeout=settings.run_timeout_s,
                ),
            )
            for name in _names(settings)
        ]
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return [
            ModelSlot(
                "ollama",
                name,
                ChatOllama(
                    model=name,
                    base_url=settings.ollama_base_url,
                    temperature=0,
                    num_predict=settings.llm_max_output_tokens,
                    reasoning=False,  # no thinking tokens: faster, none leak into answers
                ),
            )
            for name in _names(settings)
        ]
    raise ValueError(f"LLM_PROVIDER must be one of {PROVIDERS}, got {provider!r}")
