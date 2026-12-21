from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.modules.tools.base import Tool, ToolContext, ToolOutcome
from app.modules.tools.models import Order, OrderLine, Product


class GetOrderStatusArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_number: str = Field(pattern=r"^ORD-\d{4}$", description="Order number like ORD-1042")


async def _run(ctx: ToolContext, args: GetOrderStatusArgs) -> ToolOutcome:
    order = await ctx.db.scalar(
        select(Order).where(
            Order.organization_id == ctx.auth.org_id, Order.order_number == args.order_number
        )
    )
    if order is None:
        return ToolOutcome({"error": "not_found", "order_number": args.order_number})
    rows = await ctx.db.execute(
        select(Product.sku, Product.name, OrderLine.qty_ordered, OrderLine.qty_delivered)
        .join(Product, Product.id == OrderLine.product_id)
        .where(OrderLine.order_id == order.id)
        .order_by(Product.sku)
    )
    found = [(sku, name, ordered, delivered) for sku, name, ordered, delivered in rows]
    lines = [{"sku": s, "name": n, "ordered": o, "delivered": d} for s, n, o, d in found]
    return ToolOutcome(
        {
            "order_number": order.order_number,
            "status": order.status,
            "customer": order.customer_name,
            "delivery_site": order.delivery_site,
            "promised_date": order.promised_date.isoformat(),
            "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
            "notes": order.notes,
            "lines": lines,
            "outstanding_lines": sum(d < o for _, _, o, d in found),
        }
    )


TOOL = Tool(
    name="get_order_status",
    description="Look up an order's status, promised date and delivered vs ordered lines.",
    args_model=GetOrderStatusArgs,
    cls="read",
    run=_run,
)
