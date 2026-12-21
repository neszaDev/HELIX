"""The agent's tool allowlist. The model only ever sees names, descriptions and argument schemas."""

from app.modules.tools import get_order_status, lookup_product, search_knowledge
from app.modules.tools.base import Tool, ToolContext, ToolOutcome

__all__ = ["REGISTRY", "Tool", "ToolContext", "ToolOutcome"]

REGISTRY: dict[str, Tool] = {
    t.name: t for t in (search_knowledge.TOOL, lookup_product.TOOL, get_order_status.TOOL)
}
