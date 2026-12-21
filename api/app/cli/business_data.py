"""Deterministic simulated business data for the demo org: products and orders.

Fictional: Bricklore Supply Co. (demo) is a made-up construction-materials retailer.
"""

import random
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tools.models import Order, OrderLine, Product

# (prefix, category, unit, [(name, price_eur, spec)])
CATALOGUE: list[tuple[str, str, str, list[tuple[str, float, dict[str, str]]]]] = [
    (
        "TIL",
        "Tiles",
        "m2",
        [
            (
                "Porcelain floor tile 60x60 matt grey",
                24.90,
                {"size": "600x600 mm", "class": "PEI 4"},
            ),
            ("Porcelain floor tile 60x60 polished white", 29.50, {"size": "600x600 mm"}),
            ("Ceramic wall tile 30x60 gloss white", 16.40, {"size": "300x600 mm"}),
            ("Ceramic wall tile 20x20 sage", 19.80, {"size": "200x200 mm"}),
            ("Outdoor porcelain paver 20 mm sandstone", 38.00, {"thickness": "20 mm"}),
            ("Mosaic sheet glass blue mix", 42.00, {"sheet": "300x300 mm"}),
            ("Terracotta quarry tile 15x15", 21.30, {"size": "150x150 mm"}),
            ("Wood-effect porcelain plank 20x120 oak", 33.70, {"size": "200x1200 mm"}),
            ("Anti-slip tile 30x30 R11 graphite", 27.20, {"slip": "R11"}),
            ("Subway tile 7.5x15 bevelled cream", 18.60, {"size": "75x150 mm"}),
        ],
    ),
    (
        "ADH",
        "Adhesives and grout",
        "bag",
        [
            (
                "Flexible tile adhesive C2TE S1 20 kg grey",
                18.90,
                {"class": "C2TE S1", "pot life": "4 h"},
            ),
            ("Flexible tile adhesive C2TE S1 20 kg white", 21.40, {"class": "C2TE S1"}),
            ("Rapid-set tile adhesive C2F 20 kg", 24.80, {"class": "C2F", "walk on": "3 h"}),
            ("Standard tile adhesive C1T 20 kg", 11.90, {"class": "C1T"}),
            ("Epoxy grout 5 kg anthracite", 46.50, {"class": "RG"}),
            ("Cementitious grout CG2 5 kg silver grey", 9.80, {"class": "CG2WA"}),
            ("Cementitious grout CG2 5 kg white", 9.80, {"class": "CG2WA"}),
            ("Primer for porous substrates 5 l", 22.00, {"coverage": "50 m2"}),
            ("Self-levelling compound 25 kg", 19.50, {"thickness": "2-10 mm"}),
            ("Waterproofing membrane kit 7 m2", 64.00, {"coverage": "7 m2"}),
        ],
    ),
    (
        "CEM",
        "Cement and aggregates",
        "bag",
        [
            ("Portland cement CEM II 25 kg", 7.40, {"standard": "EN 197-1"}),
            ("Rapid-hardening cement 25 kg", 12.60, {"set": "15 min"}),
            ("White cement 25 kg", 15.90, {"standard": "EN 197-1"}),
            ("Building sand bulk bag 850 kg", 54.00, {"grade": "0-2 mm"}),
            ("Sharp sand bulk bag 850 kg", 58.00, {"grade": "0-4 mm"}),
            ("Gravel 10 mm bulk bag 850 kg", 61.00, {"grade": "10 mm"}),
            ("MOT type 1 sub-base bulk bag", 49.00, {"grade": "0-40 mm"}),
            ("Ready-mix concrete 20 kg", 6.90, {"strength": "C20"}),
            ("Mortar mix 20 kg", 6.20, {"class": "M4"}),
            ("Hydrated lime 20 kg", 13.20, {"type": "CL90"}),
        ],
    ),
    (
        "BRK",
        "Bricks and blocks",
        "pack",
        [
            ("Facing brick red multi pack of 400", 312.00, {"size": "215x102.5x65 mm"}),
            ("Engineering brick class B pack of 400", 356.00, {"class": "B"}),
            ("Concrete block 100 mm 7 N pack of 72", 118.00, {"strength": "7 N/mm2"}),
            ("Aerated block 100 mm pack of 60", 132.00, {"density": "600 kg/m3"}),
            ("Hollow block 215 mm pack of 40", 104.00, {"size": "440x215x215 mm"}),
            ("Paving block 200x100 charcoal pack of 488", 289.00, {"thickness": "50 mm"}),
            ("Coping stone 300 mm pack of 20", 96.00, {"width": "300 mm"}),
            ("Fire brick pack of 50", 145.00, {"rating": "1100 C"}),
            ("Glass block 190 mm clear pack of 8", 58.00, {"size": "190x190x80 mm"}),
            ("Reclaimed brick pack of 300", 390.00, {"origin": "reclaimed"}),
        ],
    ),
    (
        "TIM",
        "Timber and boards",
        "piece",
        [
            ("Treated timber 47x100 4.8 m", 11.20, {"treatment": "UC3"}),
            ("Treated timber 47x150 4.8 m", 16.80, {"treatment": "UC3"}),
            ("Plywood 18 mm 2440x1220", 49.00, {"grade": "structural"}),
            ("OSB3 board 18 mm 2440x1220", 27.50, {"grade": "OSB3"}),
            ("Cement board 12 mm 1200x800", 21.90, {"use": "tile backer"}),
            ("Plasterboard 12.5 mm 2400x1200", 9.40, {"edge": "tapered"}),
            ("Moisture-resistant plasterboard 12.5 mm", 13.60, {"edge": "tapered"}),
            ("Decking board 28x145 3.6 m", 14.20, {"species": "pine"}),
            ("Batten 25x50 4.8 m", 4.10, {"treatment": "UC2"}),
            ("Hardwood sill 2.4 m", 38.00, {"species": "sapele"}),
        ],
    ),
    (
        "TLS",
        "Tools and safety",
        "each",
        [
            ("Notched trowel 10 mm", 12.90, {"notch": "10 mm square"}),
            ("Tile cutter 600 mm manual", 89.00, {"cut length": "600 mm"}),
            ("Diamond blade 115 mm tile", 18.50, {"bore": "22.23 mm"}),
            ("Spirit level 1200 mm", 32.00, {"accuracy": "0.5 mm/m"}),
            ("Mixing paddle 120 mm", 14.40, {"shank": "M14"}),
            ("Safety goggles anti-fog", 7.90, {"standard": "EN 166"}),
            ("FFP3 dust mask pack of 5", 19.90, {"standard": "EN 149"}),
            ("Nitrile work gloves size L", 4.50, {"standard": "EN 388"}),
            ("Knee pads gel", 24.00, {"type": "gel"}),
            ("Tile levelling system kit 100 clips", 29.00, {"gap": "1-3 mm"}),
        ],
    ),
]

CUSTOMERS = [
    "Harbourline Builders",
    "Oakridge Renovations",
    "Northgate Tiling",
    "Millbrook Homes",
    "Cedar & Stone Ltd",
    "Riverside Contractors",
    "Kestrel Kitchens",
    "Larkfield Developments",
    "Summit Roofing",
    "Greenway Landscapes",
]
SITES = [
    "12 Quay Street, Portwick",
    "Unit 4, Fenmoor Industrial Estate",
    "88 Elm Avenue, Ashby",
    "Plot 7, Brookside Park",
    "3 Mill Lane, Hollowbridge",
    "45 Station Road, Westerly",
]
BASE = date(2026, 12, 1)  # the demo world's fixed calendar


def _products(org_id: uuid.UUID) -> list[Product]:
    out = []
    for prefix, category, unit, items in CATALOGUE:
        for i, (name, price, spec) in enumerate(items, start=1):
            out.append(
                Product(
                    organization_id=org_id,
                    sku=f"{prefix}-{100 + i}",
                    name=name,
                    category=category,
                    unit=unit,
                    price_cents=round(price * 100),
                    stock_qty=(i * 37) % 400 if i % 7 else 0,  # a few out of stock
                    spec=spec,
                )
            )
    return out


def _order(org_id: uuid.UUID, number: int, status: str, rng: random.Random) -> Order:
    promised = BASE + timedelta(days=rng.randint(-10, 20))
    order = Order(
        organization_id=org_id,
        order_number=f"ORD-{number}",
        customer_name=rng.choice(CUSTOMERS),
        status=status,
        delivery_site=rng.choice(SITES),
        promised_date=promised,
        delivered_at=(
            datetime(promised.year, promised.month, promised.day, 14, tzinfo=UTC)
            if status == "DELIVERED"
            else None
        ),
        notes="Supplier delay on adhesive stock." if status == "DELAYED" else None,
    )
    return order


async def seed_business_data(db: AsyncSession, org_id: uuid.UUID) -> int:
    """Seed ~60 products and 40 orders (ORD-1010..ORD-1049) once; returns rows created."""
    if await db.scalar(select(exists().where(Product.organization_id == org_id))):
        return 0
    rng = random.Random(1042)  # noqa: S311 - reproducible demo data, not security
    products = _products(org_id)
    db.add_all(products)
    await db.flush()
    statuses = ["DELIVERED"] * 16 + ["DISPATCHED"] * 6 + ["PICKING"] * 5 + ["PLACED"] * 4
    statuses += ["DELAYED"] * 4 + ["PARTIALLY_DELIVERED"] * 3 + ["CANCELLED"] * 2
    rng.shuffle(statuses)
    orders = []
    for number, status in zip(range(1010, 1050), statuses, strict=True):
        if number == 1042:
            status = "PARTIALLY_DELIVERED"
        order = _order(org_id, number, status, rng)
        db.add(order)
        await db.flush()
        picks = rng.sample(products, rng.randint(1, 4))
        if number == 1042:  # the documented example: adhesive delivered, tiles short
            picks = [products[0], products[10], products[15]]
        for i, product in enumerate(picks):
            ordered = rng.randint(2, 40)
            delivered = {
                "DELIVERED": ordered,
                "PARTIALLY_DELIVERED": ordered if i % 2 else ordered // 2,
            }.get(status, 0)
            db.add(
                OrderLine(
                    order_id=order.id,
                    product_id=product.id,
                    qty_ordered=ordered,
                    qty_delivered=delivered,
                )
            )
        orders.append(order)
    await db.commit()
    return len(products) + len(orders)
