"""The judge cache reuses a verdict only when every input that can change it is identical (M-29)."""

import uuid
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import Settings
from app.infrastructure.llm.factory import ModelSlot, build_slots
from app.infrastructure.llm.fake import FakeChatModel
from app.infrastructure.llm.guarded import GuardedModel
from app.modules.agent.models import LlmCall
from app.modules.auth.models import User
from app.modules.evaluations import judge as judge_module
from app.modules.evaluations import service, suites
from app.modules.evaluations.judge import judge_inputs, judge_key, judge_messages
from app.modules.evaluations.models import EvaluationResult
from tests.test_eval_suites import demo, full, maker_for  # noqa: F401  (demo is a fixture)
from tests.test_llm import Provider429

pytestmark = pytest.mark.anyio

FAKE = ModelSlot("fake", "fake", FakeChatModel())
QUESTION, CONTEXT, ANSWER = "How long?", "| Returns within 30 days.", "30 days [DOC-01 p.1]"


def key(
    *,
    case: str = "ans-001",
    slot: ModelSlot = FAKE,
    max_tokens: int = 1024,
    endpoint: str = "",
    question: str = QUESTION,
    context: str = CONTEXT,
    answer: str = ANSWER,
) -> str:
    return judge_key(
        judge_inputs(case, slot, max_tokens, endpoint, judge_messages(question, context, answer))
    )


# --- the key itself ---------------------------------------------------------------------------


def test_identical_inputs_give_the_same_key() -> None:
    assert key() == key()
    assert len(key()) == 64  # sha256 hex


@pytest.mark.parametrize(
    "change",
    [
        {"context": "| Returns within 14 days."},
        {"answer": "14 days [DOC-01 p.1]"},
        {"question": "How long is the return window?"},
        {"slot": ModelSlot("fake", "other-judge", FakeChatModel())},
        {"slot": ModelSlot("groq", "fake", FakeChatModel())},
        {"max_tokens": 512},
        {"endpoint": "http://other-host:11434"},
        {"case": "ans-002"},
    ],
)
def test_each_judge_input_changes_the_key(change: dict[str, Any]) -> None:
    assert key(**change) != key()


def test_context_order_changes_the_key() -> None:
    a, b = "[DOC-01 p.1]\nReturns within 30 days.", "[DOC-02 p.3]\nOpened tiles cost 15 percent."
    assert key(context=f"{a}\n\n{b}") != key(context=f"{b}\n\n{a}")


def test_the_rubric_changes_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    before = key()
    monkeypatch.setattr(judge_module, "SYSTEM", judge_module.SYSTEM + " Be strict.")
    assert key() != before


def test_the_judge_version_changes_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    before = key()
    monkeypatch.setattr(judge_module, "JUDGE_VERSION", judge_module.JUDGE_VERSION + 1)
    assert key() != before


def test_field_boundaries_cannot_collide() -> None:
    # A plain concatenation would give "ab" + "c" == "a" + "bc".
    assert key(question="ab", context="c") != key(question="a", context="bc")


def test_dict_insertion_order_does_not_change_the_key() -> None:
    inputs = judge_inputs("ans-001", FAKE, 1024, "", judge_messages(QUESTION, CONTEXT, ANSWER))
    reordered = dict(reversed(list(inputs.items())))
    assert list(reordered) != list(inputs)
    assert judge_key(reordered) == judge_key(inputs)


def test_the_key_holds_no_secret() -> None:
    inputs = judge_inputs("ans-001", FAKE, 1024, "", judge_messages(QUESTION, CONTEXT, ANSWER))
    assert set(inputs) == {
        "version",
        "case",
        "provider",
        "model",
        "max_tokens",
        "endpoint",
        "messages",
    }


# --- scoring one case with the cache ------------------------------------------------------------


def case(expected: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": "ans-001",
        "category": "answer",
        "question": QUESTION,
        "expected": expected if expected is not None else [{"doc": "doc-1.pdf", "page": 1}],
    }


def outcome(answer: str = ANSWER, context: str = CONTEXT) -> suites.Outcome:
    return suites.Outcome(
        run_id=uuid.uuid4(),
        status="COMPLETED",
        error_code=None,
        tools=["search_knowledge"],
        statuses=["SUCCEEDED"],
        answer=answer,
        cited=[("doc-1.pdf", 1)],
        context=context,
        ticket_created=False,
    )


def judge_for(
    db: AsyncSession, org: User, settings: Settings, chat: FakeChatModel, model: str = "fake"
) -> GuardedModel:
    slots = [ModelSlot("fake", model, chat)]
    return GuardedModel(
        slots, maker_for(db), org.organization_id, None, settings, purpose="eval_judge"
    )


def cache_from(rows: list[dict[str, Any]]) -> suites.JudgeCache:
    """The same rule service._judge_cache applies to stored rows."""
    return {
        r["details"]["judge_key"]: (
            r["metrics"]["faithfulness"],
            r["details"].get("judge_rationale", ""),
            r["details"]["judge_model"],
        )
        for r in rows
        if "faithfulness" in r["metrics"] and "judge_key" in r["details"]
    }


async def test_unchanged_inputs_reuse_the_verdict(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    chat = FakeChatModel()
    model = judge_for(db, org_a, app_settings, chat)
    first = await suites._score_answer(model, case(), outcome(), {})
    assert chat._calls == 1 and first["metrics"]["faithfulness"] == 1.0
    assert first["details"]["judge_model"] == "fake/fake"
    again = await suites._score_answer(model, case(), outcome(), cache_from([first]))
    assert chat._calls == 1  # not judged again
    assert again["metrics"]["faithfulness"] == first["metrics"]["faithfulness"]
    assert again["details"]["judge_key"] == first["details"]["judge_key"]


@pytest.mark.parametrize(
    "changed",
    [
        {"context": "| Returns within 14 days."},
        {"answer": "14 days [DOC-01 p.1]"},
    ],
)
async def test_a_changed_input_is_judged_again(
    db: AsyncSession, org_a: User, app_settings: Settings, changed: dict[str, str]
) -> None:
    chat = FakeChatModel()
    model = judge_for(db, org_a, app_settings, chat)
    first = await suites._score_answer(model, case(), outcome(), {})
    await suites._score_answer(model, case(), outcome(**changed), cache_from([first]))
    assert chat._calls == 2


async def test_another_judge_model_judges_again(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    first_chat, second_chat = FakeChatModel(), FakeChatModel()
    first = await suites._score_answer(
        judge_for(db, org_a, app_settings, first_chat), case(), outcome(), {}
    )
    other = judge_for(db, org_a, app_settings, second_chat, model="other-judge")
    row = await suites._score_answer(other, case(), outcome(), cache_from([first]))
    assert second_chat._calls == 1 and row["details"]["judge_model"] == "fake/other-judge"


async def test_a_changed_rubric_judges_again(
    db: AsyncSession, org_a: User, app_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = FakeChatModel()
    model = judge_for(db, org_a, app_settings, chat)
    first = await suites._score_answer(model, case(), outcome(), {})
    monkeypatch.setattr(judge_module, "SYSTEM", judge_module.SYSTEM + " Be strict.")
    await suites._score_answer(model, case(), outcome(), cache_from([first]))
    assert chat._calls == 2


async def test_changed_expected_refs_rescore_citations_and_keep_the_verdict(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    """The judge never sees the expected references: only the metrics that use them change."""
    chat = FakeChatModel()
    model = judge_for(db, org_a, app_settings, chat)
    first = await suites._score_answer(model, case(), outcome(), {})
    assert first["metrics"]["citation_correctness"] == 1.0
    moved = case(expected=[{"doc": "doc-2.pdf", "page": 4}])
    again = await suites._score_answer(model, moved, outcome(), cache_from([first]))
    assert chat._calls == 1
    assert again["metrics"]["citation_correctness"] == 0.0 and not again["passed"]
    assert again["details"]["expected"] == [{"doc": "doc-2.pdf", "page": 4}]


class ProseJudge(FakeChatModel):
    """A judge reply with no JSON verdict."""

    def _next(self, messages: Any) -> AIMessage:
        reply = super()._next(messages)
        return AIMessage("Looks fine to me.", usage_metadata=reply.usage_metadata)


async def test_an_unparseable_verdict_is_not_reusable(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    chat = ProseJudge()
    model = judge_for(db, org_a, app_settings, chat)
    first = await suites._score_answer(model, case(), outcome(), {})
    assert first["details"]["judge_error"] == "unparseable"
    assert "judge_key" not in first["details"] and "faithfulness" not in first["metrics"]
    await suites._score_answer(model, case(), outcome(), cache_from([first]))
    assert chat._calls == 2


# --- the stored cache ----------------------------------------------------------------------------


async def test_stored_verdicts_from_before_the_key_are_not_reused(
    db: AsyncSession,
    demo: Any,  # noqa: F811  (the fixture imported above)
    app_settings: Settings,
) -> None:
    """Rows written before M-29 carry no judge_key: they stay in place and are never reused."""
    judged = select(LlmCall).where(LlmCall.purpose == "eval_judge")
    await full(db, demo, app_settings, FakeChatModel(), limit=2)
    first = len(list(await db.scalars(judged)))
    assert first > 0
    for row in await db.scalars(select(EvaluationResult)):
        if "judge_key" in row.details:
            row.details = {k: v for k, v in row.details.items() if k != "judge_key"}
            flag_modified(row, "details")
    await db.commit()
    assert await service._judge_cache(db, demo.org.id) == {}
    await full(db, demo, app_settings, FakeChatModel(), limit=2)
    assert len(list(await db.scalars(judged))) == 2 * first


def test_judge_model_settings_are_pinned_to_the_judge_version(app_settings: Settings) -> None:
    """A tripwire: these model settings change verdicts without changing the judge messages.
    If one changes, bump judge.JUDGE_VERSION and update this test."""
    assert judge_module.JUDGE_VERSION == 1
    ollama = build_slots(
        app_settings.model_copy(update={"llm_provider": "ollama", "llm_model": "m"})
    )[0].chat
    assert (ollama.temperature, ollama.reasoning) == (0, False)  # type: ignore[attr-defined]
    keyed = app_settings.model_copy(
        update={"llm_provider": "groq", "llm_model": "m", "groq_api_key": "not-a-key"}
    )
    groq = build_slots(keyed)[0].chat
    assert groq.temperature == pytest.approx(0, abs=1e-6)  # type: ignore[attr-defined]
    assert groq.max_retries == 0  # type: ignore[attr-defined]


class Throttled(FakeChatModel):
    """Every call hits a provider limit, so the judge falls back to the next slot."""

    async def _astream(self, *args: Any, **kwargs: Any) -> Any:
        raise Provider429(None)
        yield  # pragma: no cover


async def test_a_fallback_verdict_is_not_reused_for_the_first_model(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    primary, fallback = Throttled(), FakeChatModel()
    slots = [ModelSlot("fake", "primary", primary), ModelSlot("fake", "fallback", fallback)]
    model = GuardedModel(
        slots, maker_for(db), org_a.organization_id, None, app_settings, purpose="eval_judge"
    )
    first = await suites._score_answer(model, case(), outcome(), {})
    assert first["details"]["judge_model"] == "fake/fallback" and fallback._calls == 1
    # The first model is still listed first: its own verdict is wanted, not the fallback's.
    await suites._score_answer(model, case(), outcome(), cache_from([first]))
    assert fallback._calls == 2
    # With the fallback model first, its verdict is reused.
    swapped = GuardedModel(
        slots[::-1], maker_for(db), org_a.organization_id, None, app_settings, purpose="eval_judge"
    )
    await suites._score_answer(swapped, case(), outcome(), cache_from([first]))
    assert fallback._calls == 2
