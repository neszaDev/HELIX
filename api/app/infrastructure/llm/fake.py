"""Deterministic offline chat model for tests, CI and `LLM_PROVIDER=fake`.

Scripted mode replays the given messages in order. Rule mode (no script) imitates a careful
support agent: "ticket" proposes create_support_ticket, order numbers go to get_order_status,
everything else to search_knowledge, and the answer cites the first source or says the
knowledge base has no answer.
"""

import json
import re
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from pydantic import PrivateAttr

# The eval judge's system prompt starts with this; the fake answers it with a fixed verdict.
JUDGE_MARKER = "You grade answers for faithfulness."
ORDER = re.compile(r"\bORD-\d{4}\b", re.IGNORECASE)
TICKET = re.compile(r"\bticket\b", re.IGNORECASE)
CATEGORIES = (
    ("damag", "DAMAGED"),
    ("broken", "DAMAGED"),
    ("late", "DELAYED"),
    ("delay", "DELAYED"),
    ("wrong", "WRONG_ITEM"),
    ("return", "RETURN"),
    ("refund", "RETURN"),
    ("invoice", "BILLING"),
    ("bill", "BILLING"),
)


def _ticket_args(question: str, order: str | None) -> dict[str, Any]:
    lowered = question.lower()
    category = next((c for word, c in CATEGORIES if word in lowered), "OTHER")
    return {
        "title": f"Customer issue{' on ' + order if order else ''}",
        "description": question[:2000],
        "category": category,
        "priority": "URGENT" if "urgent" in lowered else "MEDIUM",
        "order_number": order,
    }


def _words(text: str) -> int:
    return max(1, len(text.split()))


def _answer_from_tool(content: str) -> str:
    try:
        data = json.loads(content)
    except ValueError:
        return "I could not read the tool result, so I can't answer that reliably."
    if "ticket" in data:
        return f"Created ticket {data['ticket']['code']}: {data['ticket']['title']}."
    if "order_number" in data and "status" in data:
        lines = ", ".join(
            f"{ln['name']}: {ln['delivered']} of {ln['ordered']} delivered" for ln in data["lines"]
        )
        return (
            f"Order {data['order_number']} is {data['status'].replace('_', ' ').lower()}, "
            f"promised for {data['promised_date']}. {lines}."
        )
    if data.get("error") == "not_found":
        return f"I couldn't find {data.get('order_number', 'that')} in this organisation."
    if "products" in data:
        if not data["products"]:
            return "No matching product was found."
        p = data["products"][0]
        price = f"{p['price']} per {p['unit']}"
        return f"{p['name']} ({p['sku']}) costs {price}; {p['stock_qty']} in stock."
    if data.get("insufficient") or not data.get("sources"):
        return "That is not in the knowledge base, so I can't answer it from the documents."
    code = data["sources"][0]["code"]
    quoted = [ln[2:] for ln in str(data.get("context", "")).splitlines() if ln.startswith("| ")]
    snippet = quoted[0] if quoted else "The policy covers this"
    return f"{snippet} [{code}]"


class FakeChatModel(BaseChatModel):
    script: list[AIMessage] | None = None
    _calls: int = PrivateAttr(default=0)

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(
        self, tools: Sequence[Any], **kwargs: Any
    ) -> Runnable[LanguageModelInput, AIMessage]:
        return self  # tool schemas are irrelevant to scripted or rule replies

    def _next(self, messages: list[BaseMessage]) -> AIMessage:
        self._calls += 1
        if self.script is not None:
            reply = self.script[min(self._calls, len(self.script)) - 1].model_copy()
        else:
            reply = self._rule(messages)
        usage_in = sum(_words(str(m.content)) for m in messages)
        usage_out = _words(str(reply.content)) + 5 * len(reply.tool_calls)
        reply.usage_metadata = {
            "input_tokens": usage_in,
            "output_tokens": usage_out,
            "total_tokens": usage_in + usage_out,
        }
        return reply

    def _rule(self, messages: list[BaseMessage]) -> AIMessage:
        if str(messages[0].content).startswith(JUDGE_MARKER):
            return AIMessage('{"score": 1.0, "rationale": "fake judge"}')
        last_human = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        question = str(messages[last_human].content)
        results = [m for m in messages[last_human:] if isinstance(m, ToolMessage)]
        if results:
            return AIMessage(_answer_from_tool(str(results[-1].content)))
        found = ORDER.search(question)
        order = found.group(0).upper() if found else None
        if TICKET.search(question):
            name, args = "create_support_ticket", _ticket_args(question, order)
        elif order:
            name, args = "get_order_status", {"order_number": order}
        else:
            name, args = "search_knowledge", {"query": question[:500]}
        call_id = f"call_{self._calls}"
        return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        reply = self._next(messages)
        words = re.findall(r"\S+\s*", str(reply.content))
        for word in words:
            yield ChatGenerationChunk(message=AIMessageChunk(content=word))
        yield ChatGenerationChunk(
            message=AIMessageChunk(
                content="",
                tool_call_chunks=[
                    {"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"], "index": i}
                    for i, c in enumerate(reply.tool_calls)
                ],
                usage_metadata=reply.usage_metadata,
            )
        )
