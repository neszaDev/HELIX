import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.business_data import seed_business_data
from app.core.config import Settings
from app.core.deps import AuthContext
from app.modules.auth.models import User
from app.modules.tools.models import Order, Product
from app.modules.tools.registry import REGISTRY, ToolContext
from tests.test_rag import CEMENT, TILES, add_doc

pytestmark = pytest.mark.anyio


def ctx(user: User, db: AsyncSession, settings: Settings) -> ToolContext:
    auth = AuthContext(user.id, user.organization_id, "EMPLOYEE", False, uuid.uuid4())
    return ToolContext(auth=auth, db=db, settings=settings, run_id=uuid.uuid4(), step=1)


async def call(name: str, c: ToolContext, **args: object) -> dict[str, object]:
    tool = REGISTRY[name]
    return (await tool.run(c, tool.args_model(**args))).result


async def test_registry_is_the_allowlist_with_one_write_tool() -> None:
    assert {name: t.cls for name, t in REGISTRY.items()} == {
        "search_knowledge": "read",
        "lookup_product": "read",
        "get_order_status": "read",
        "create_support_ticket": "write",
    }
    assert REGISTRY["create_support_ticket"].preflight is not None


async def test_business_seed_is_idempotent(db: AsyncSession, org_a: User) -> None:
    first = await seed_business_data(db, org_a.organization_id)
    assert first > 0
    assert await seed_business_data(db, org_a.organization_id) == 0
    org = org_a.organization_id
    products = await db.scalar(select(func.count()).where(Product.organization_id == org))
    orders = await db.scalar(select(func.count()).where(Order.organization_id == org))
    assert products is not None and products >= 50 and orders is not None and orders >= 35
    statuses = set(await db.scalars(select(Order.status).where(Order.organization_id == org)))
    assert {"DELAYED", "PARTIALLY_DELIVERED", "DELIVERED"} <= statuses


async def test_lookup_product_by_sku_and_query(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    await seed_business_data(db, org_a.organization_id)
    c = ctx(org_a, db, app_settings)
    sku = await db.scalar(
        select(Product.sku).where(Product.organization_id == org_a.organization_id).limit(1)
    )
    assert sku is not None
    exact = await call("lookup_product", c, sku=sku)
    assert [p["sku"] for p in exact["products"]] == [sku]  # type: ignore[index, union-attr]
    found = await call("lookup_product", c, query="adhesive")
    products = found["products"]
    assert isinstance(products, list) and 1 <= len(products) <= 5
    assert all("adhesive" in p["name"].lower() for p in products)
    assert set(products[0]) == {"sku", "name", "category", "unit", "price", "stock_qty", "spec"}


def test_lookup_product_requires_exactly_one_arg() -> None:
    args = REGISTRY["lookup_product"].args_model
    for bad in ({}, {"sku": "TIL-101", "query": "tile"}, {"sku": "tile"}, {"query": "x"}):
        with pytest.raises(ValidationError):
            args(**bad)


async def test_order_status_reports_lines_and_shortfall(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    await seed_business_data(db, org_a.organization_id)
    r = await call("get_order_status", ctx(org_a, db, app_settings), order_number="ORD-1042")
    assert r["order_number"] == "ORD-1042" and r["status"] == "PARTIALLY_DELIVERED"
    lines = r["lines"]
    assert isinstance(lines, list) and lines
    assert set(lines[0]) == {"sku", "name", "ordered", "delivered"}
    assert r["outstanding_lines"] == sum(ln["delivered"] < ln["ordered"] for ln in lines) > 0
    assert isinstance(r["promised_date"], str)


async def test_order_tool_is_org_scoped(
    db: AsyncSession, org_a: User, org_b: User, app_settings: Settings
) -> None:
    await seed_business_data(db, org_a.organization_id)
    r = await call("get_order_status", ctx(org_b, db, app_settings), order_number="ORD-1042")
    assert r == {"error": "not_found", "order_number": "ORD-1042"}
    p = await call("lookup_product", ctx(org_b, db, app_settings), query="adhesive")
    assert p == {"products": []}


def test_order_args_reject_bad_number_and_extra_keys() -> None:
    args = REGISTRY["get_order_status"].args_model
    with pytest.raises(ValidationError):
        args(order_number="1042")
    with pytest.raises(ValidationError):
        args(order_number="ORD-1042", org_id=str(uuid.uuid4()))


async def test_search_knowledge_tool_returns_codes(
    db: AsyncSession, org_a: User, app_settings: Settings
) -> None:
    await add_doc(db, org_a.organization_id, 1, [TILES, CEMENT])
    c = ctx(org_a, db, app_settings.model_copy(update={"similarity_threshold": 0.3}))
    tool = REGISTRY["search_knowledge"]
    out = await tool.run(c, tool.args_model(query="Can I return opened tiles?"))
    assert out.result["insufficient"] is False and out.retrieved
    sources = out.result["sources"]
    assert isinstance(sources, list) and sources[0]["code"].startswith("DOC-01")
    assert "[1] DOC-01" in str(out.result["context"])
    empty = await tool.run(
        ctx(org_a, db, app_settings.model_copy(update={"similarity_threshold": 0.99})),
        tool.args_model(query="Who won the football world cup?"),
    )
    assert empty.result == {"insufficient": True, "sources": [], "context": ""}
    assert empty.retrieved == []


# Brief §9 M4: "ord-1042" or "abc-123" from the model was rejected; ids are case-insensitive
# to people. The schema the provider checks must accept them too.
def test_order_numbers_and_skus_are_case_insensitive() -> None:
    import re

    from app.modules.tools.create_support_ticket import CreateSupportTicketArgs
    from app.modules.tools.get_order_status import GetOrderStatusArgs
    from app.modules.tools.lookup_product import LookupProductArgs

    assert GetOrderStatusArgs(order_number=" ord-1042 ").order_number == "ORD-1042"
    assert LookupProductArgs(sku="abc-123").sku == "ABC-123"
    ticket = CreateSupportTicketArgs.model_json_schema()["properties"]["order_number"]
    patterns = [
        GetOrderStatusArgs.model_json_schema()["properties"]["order_number"]["pattern"],
        LookupProductArgs.model_json_schema()["properties"]["sku"]["anyOf"][0]["pattern"],
        ticket["anyOf"][0]["pattern"],
    ]
    assert all(
        re.match(p, v) for p, v in zip(patterns, ["ord-1042", "abc-123", "Ord-1042"], strict=True)
    )
