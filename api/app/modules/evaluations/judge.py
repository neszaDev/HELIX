"""Faithfulness judge: an LLM grades how much of an answer the retrieved context supports.

The verdict is JSON; anything that does not parse to a score in 0..1 is no verdict (never 0 or 1).
Prompts and answers are never logged.
"""

import json
import re
from typing import Annotated

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError

from app.infrastructure.llm.fake import JUDGE_MARKER
from app.infrastructure.llm.guarded import GuardedModel

SYSTEM = (
    f"{JUDGE_MARKER} Read the CONTEXT and the ANSWER. Score the share of the answer's factual "
    "claims that the CONTEXT supports, from 0 (none) to 1 (all). An answer that says the "
    "information is not available, with no factual claims, scores 1. Reply with JSON only: "
    '{"score": <number 0..1>, "rationale": "<at most two sentences>"}'
)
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


async def judge(model: GuardedModel, question: str, context: str, answer: str) -> Verdict | None:
    async def ignore(_: str) -> None:
        return None

    prompt = f"QUESTION:\n{question}\n\nCONTEXT:\n{context or '(none)'}\n\nANSWER:\n{answer}"
    message, _ = await model.call([SystemMessage(SYSTEM), HumanMessage(prompt)], [], ignore)
    return parse_verdict(str(message.content))
