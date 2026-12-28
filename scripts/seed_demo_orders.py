"""Seed demo customer orders and order items.

The seed is idempotent and expects the demo products from ``seed_demo_data.py``
to exist already.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select, update

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.security import hash_password
from app.db import session_factory
from app.models.order import Order, OrderItem
from app.models.product import Product
from app.models.user import User

CUSTOMER_EMAIL = "user@example.com"
LEGACY_CUSTOMER_EMAIL = "demo-customer@example.com"
CUSTOMER_PASSWORD = "stringst"
ORDER_IDS = (
    UUID("10000000-0000-0000-0000-000000000001"),
    UUID("10000000-0000-0000-0000-000000000002"),
    UUID("10000000-0000-0000-0000-000000000003"),
    UUID("10000000-0000-0000-0000-000000000004"),
)


async def seed() -> None:
    if get_settings().is_production:
        raise SystemExit("Refusing to run a development script with ENVIRONMENT=production")
    async with session_factory() as session:
        customer = await session.scalar(select(User).where(User.email == CUSTOMER_EMAIL))
        legacy_customer = await session.scalar(
            select(User).where(User.email == LEGACY_CUSTOMER_EMAIL)
        )
        if customer is None:
            customer = legacy_customer or User(
                email=CUSTOMER_EMAIL,
                full_name="Demo Customer",
                hashed_password=hash_password(CUSTOMER_PASSWORD),
                role="user",
            )
            customer.email = CUSTOMER_EMAIL
            customer.hashed_password = hash_password(CUSTOMER_PASSWORD)
            customer.full_name = "Demo Customer"
            session.add(customer)
            await session.flush()
        else:
            customer.hashed_password = hash_password(CUSTOMER_PASSWORD)
            customer.full_name = "Demo Customer"

        if legacy_customer is not None and legacy_customer.id != customer.id:
            await session.execute(
                update(Order)
                .where(Order.user_id == legacy_customer.id)
                .values(user_id=customer.id)
            )
            await session.execute(delete(User).where(User.id == legacy_customer.id))

        products = list(
            (
                await session.scalars(
                    select(Product)
                    .where(Product.name.like("Demo Product %"))
                    .order_by(Product.name)
                )
            ).all()
        )
        if len(products) < 6:
            raise RuntimeError("Run scripts/seed_demo_data.py before seeding orders.")

        order_specs = (
            ("paid", ((0, 1), (1, 2))),
            ("paid", ((2, 1), (3, 1), (4, 2))),
            ("cancelled", ((1, 3), (5, 1))),
            ("refunded", ((0, 2), (2, 1), (5, 2))),
        )
        created_at = datetime.now(UTC)

        for index, (status, item_specs) in enumerate(order_specs):
            order_id = ORDER_IDS[index]
            order = await session.get(Order, order_id)
            if order is not None:
                continue

            items = [
                OrderItem(
                    product_id=products[product_index].id,
                    quantity=quantity,
                    unit_price=products[product_index].price,
                )
                for product_index, quantity in item_specs
            ]
            total = sum(
                (item.unit_price * item.quantity for item in items),
                Decimal("0.00"),
            )
            order = Order(
                id=order_id,
                user_id=customer.id,
                status=status,
                total_amount=total,
                created_at=created_at - timedelta(days=len(order_specs) - index),
                updated_at=created_at - timedelta(days=len(order_specs) - index),
                items=items,
            )
            session.add(order)

        await session.commit()
        print(f"Seeded demo orders for {CUSTOMER_EMAIL}.")
        print(f"Login password: {CUSTOMER_PASSWORD}")


if __name__ == "__main__":
    asyncio.run(seed())
