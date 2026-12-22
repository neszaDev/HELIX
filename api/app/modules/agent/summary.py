"""A reasoning summary built from the recorded steps: no hidden chain-of-thought, no LLM call."""

from typing import Any

_END = {
    None: "answered",
    "iteration_limit": "stopped: iteration limit reached",
    "token_budget": "stopped: token budget reached",
    "quota_exceeded": "stopped: model quota exhausted",
    "rejected": "not created",
    "awaiting_approval": "",  # paused: the run has no end yet
}
_NOUN = {
    "search_knowledge": "knowledge search",
    "lookup_product": "product lookup",
    "get_order_status": "order lookup",
    "create_support_ticket": "ticket",
}


def _step(step: dict[str, Any]) -> str:
    tool, status, args = step["tool"], step["status"], step["arguments"] or {}
    if tool not in _NOUN:
        return f"rejected unknown tool {tool}"
    if tool == "create_support_ticket" and status in ("AWAITING_APPROVAL", "REJECTED"):
        return "proposed ticket (awaiting approval)" if status != "REJECTED" else "ticket rejected"
    if status == "TIMED_OUT":
        return f"{_NOUN[tool]} timed out"
    if status != "SUCCEEDED":
        return f"{_NOUN[tool]} failed"
    result = step["result"] or {}
    if tool == "search_knowledge":
        n = len(result.get("sources", []))
        return (
            f"searched knowledge ({n} source{'s' if n != 1 else ''})"
            if n
            else ("searched knowledge (no match)")
        )
    if tool == "get_order_status":
        return f"looked up {args.get('order_number', 'an order')}"
    if tool == "create_support_ticket":
        return f"created ticket {result['ticket']['code']}"
    return f"looked up product {args.get('sku') or repr(args.get('query', ''))}"


def summarise(steps: list[dict[str, Any]], stop: str | None) -> str:
    parts = [p for p in [*(_step(s) for s in steps), _END[stop]] if p]
    text = " → ".join(parts)
    return text[:1].upper() + text[1:]
