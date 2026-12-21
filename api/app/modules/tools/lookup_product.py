from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.modules.tools.base import Tool, ToolContext, ToolOutcome
from app.modules.tools.models import Product


class LookupProductArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str | None = Field(None, pattern=r"^[A-Z]{2,4}-\d{3,5}$", description="Exact SKU")
    query: str | None = Field(None, min_length=2, max_length=100, description="Name search")

    @model_validator(mode="after")
    def exactly_one(self) -> Self:
        if (self.sku is None) == (self.query is None):
            raise ValueError("give exactly one of sku or query")
        return self


def _out(p: Product) -> dict[str, object]:
    return {
        "sku": p.sku,
        "name": p.name,
        "category": p.category,
        "unit": p.unit,
        "price": f"{p.price_cents / 100:.2f} EUR",
        "stock_qty": p.stock_qty,
        "spec": p.spec,
    }


async def _run(ctx: ToolContext, args: LookupProductArgs) -> ToolOutcome:
    stmt = select(Product).where(Product.organization_id == ctx.auth.org_id)
    if args.sku:
        stmt = stmt.where(Product.sku == args.sku)
    else:
        assert args.query is not None
        like = args.query.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        stmt = stmt.where(Product.name.ilike(f"%{like}%", escape="\\")).order_by(Product.sku)
    rows = await ctx.db.scalars(stmt.limit(5))
    return ToolOutcome({"products": [_out(p) for p in rows]})


TOOL = Tool(
    name="lookup_product",
    description="Find products by exact SKU (e.g. TIL-101) or by name; returns up to 5.",
    args_model=LookupProductArgs,
    cls="read",
    run=_run,
)
