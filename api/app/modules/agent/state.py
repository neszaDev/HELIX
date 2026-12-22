from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    iterations: int
    input_tokens: int
    output_tokens: int
    retrieved: list[Any]  # rag.retrieve.Retrieved, collected for citation validation
    steps: list[dict[str, Any]]  # {tool, status, arguments, result} per tool call, in order
    model: str  # "provider/model" of the last call
    stop: str | None  # iteration_limit | token_budget | quota_exceeded | rejected
    # The write call waiting for a person: {tool_call_id, call_id, name, arguments, step}
    pending: dict[str, Any] | None
