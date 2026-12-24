"""Faithfulness judge: an LLM grades how much of an answer the retrieved context supports.

The verdict is JSON; anything that does not parse to a score in 0..1 is no verdict (never 0 or 1).
Prompts and answers are never logged.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Annotated, Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError

from app.infrastructure.llm.factory import ModelSlot
from app.infrastructure.llm.fake import JUDGE_MARKER
from app.infrastructure.llm.guarded import GuardedModel

SYSTEM = (
    f"{JUDGE_MARKER} Read the CONTEXT and the ANSWER. Score the share of the answer's factual "
    "claims that the CONTEXT supports, from 0 (none) to 1 (all). An answer that says the "
    "information is not available, with no factual claims, scores 1. Reply with JSON only: "
    '{"score": <number 0..1>, "rationale": "<at most two sentences>"}'
)
# Bump when a verdict can change without the messages changing: parse_verdict, the score scale,
# or the judge's model parameters (temperature in llm/factory.py). Old cache keys then miss.
JUDGE_VERSION = 1
OBJECT = re.compile(r"\{.*?\}", re.DOTALL)


class Verdict(BaseModel):
    score: Annotated[float, Field(ge=0, le=1, strict=False)]
    rationale: Annotated[str, Field(max_length=400)] = ""


def parse_verdict(text: str) -> Verdict | None:
    """The first JSON object in the reply (code fences and prose around it are fine)."""
    for match in OBJECT.finditer(text):
        try:
            data = json.loads(match.group(0))
        except ValueError:
            continue
        score = data.get("score") if isinstance(data, dict) else None
        if not isinstance(score, int | float) or isinstance(score, bool):
            return None
        try:
            return Verdict.model_validate(
                {**data, "rationale": str(data.get("rationale", ""))[:400]}
            )
        except ValidationError:
            return None
    return None


def judge_messages(question: str, context: str, answer: str) -> list[BaseMessage]:
    """Exactly what the judge reads: the rubric, then the question, context and answer."""
    prompt = f"QUESTION:\n{question}\n\nCONTEXT:\n{context or '(none)'}\n\nANSWER:\n{answer}"
    return [SystemMessage(SYSTEM), HumanMessage(prompt)]


def judge_inputs(
    case_id: str, slot: ModelSlot, max_tokens: int, endpoint: str, messages: list[BaseMessage]
) -> dict[str, Any]:
    """Everything that can change a verdict. No keys or settings beyond these."""
    return {
        "version": JUDGE_VERSION,
        "case": case_id,
        "provider": slot.provider,
        "model": slot.model,
        "max_tokens": max_tokens,
        "endpoint": endpoint,  # a self-hosted server can serve other weights under one tag
        "messages": [[m.type, m.content] for m in messages],
    }


def judge_key(inputs: Mapping[str, Any]) -> str:
    """sha256 of canonical JSON: sorted keys and quoted fields, so no two inputs can collide."""
    blob = json.dumps(inputs, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


async def judge(
    model: GuardedModel, messages: list[BaseMessage]
) -> tuple[Verdict | None, ModelSlot]:
    """The verdict and the model slot that gave it (a fallback when the first is unavailable)."""

    async def ignore(_: str) -> None:
        return None

    message, slot = await model.call(messages, [], ignore)
    return parse_verdict(str(message.content)), slot
