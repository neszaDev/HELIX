"""Imports every model so Base.metadata is complete (Alembic autogenerate, tests)."""

from app.core.ratelimit import UsageCounter
from app.infrastructure.db import Base
from app.infrastructure.llm.breaker import LlmBreaker
from app.modules.agent.models import AgentRun, LlmCall, ToolCall
from app.modules.auth.models import AuthSession, Organization, User
from app.modules.conversations.models import Conversation, Message
from app.modules.documents.models import Document, DocumentChunk, DocumentFile
from app.modules.evaluations.models import EvaluationResult, EvaluationRun
from app.modules.tools.models import Order, OrderLine, Product, SupportTicket

__all__ = [
    "AgentRun",
    "AuthSession",
    "Base",
    "Conversation",
    "Document",
    "DocumentChunk",
    "DocumentFile",
    "EvaluationResult",
    "EvaluationRun",
    "LlmBreaker",
    "LlmCall",
    "Message",
    "Order",
    "OrderLine",
    "Organization",
    "Product",
    "SupportTicket",
    "ToolCall",
    "UsageCounter",
    "User",
]
