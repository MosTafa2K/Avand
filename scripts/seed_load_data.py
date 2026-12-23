"""Seed a large dataset for load-testing the analytics endpoints.

Creates (idempotently): an admin user, categories, seed vendors/booths/products,
seed customers, and many paid/cancelled orders.

Usage:
    uv run python scripts/seed_load_data.py
    uv run python scripts/seed_load_data.py --orders 200000
    uv run python scripts/seed_load_data.py --reset        # rebuild seed orders

DEVELOPMENT ONLY: it creates accounts with well-known passwords.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import random
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from sqlalchemy import bindparam, delete, func, insert, select, text, update

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.security import hash_password
from app.db import session_factory
from app.models.booth import Booth
from app.models.category import Category
from app.models.order import Order, OrderItem, Payment
from app.models.product import Product
from app.models.user import User
from app.models.vendor import Vendor

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "AdminPassword123!"
SEED_PASSWORD = "SeedPassword123!"
VENDOR_PREFIX = "seed-vendor-"
CUSTOMER_PREFIX = "seed-customer-"
BATCH = 5000

CATEGORIES = (
    ("الکترونیک", "electronics"),
    ("لوازم خانه", "home"),
    ("پوشاک", "clothing"),
    ("کتاب و لوازم تحریر", "books"),
    ("ورزش و سفر", "sports"),
    ("زیبایی و سلامت", "beauty"),
    ("خوراکی", "food"),
    ("اسباب‌بازی", "toys"),
    ("ابزار و تجهیزات", "tools"),
    ("صنایع دستی", "handicrafts"),
    ("لوازم اداری", "office"),
    ("موبایل و لوازم جانبی", "mobile"),
)
CITIES = ("تهران", "مشهد", "اصفهان", "شیراز", "تبریز")
NOUNS = ("گوشی", "لپ‌تاپ", "هدفون", "کیف", "کفش", "چراغ", "صندلی", "ماگ", "کوله‌پشتی", "ساعت")
VARIANTS = ("آبی", "مشکی", "سفید", "قرمز", "سبز", "طلایی", "نقره‌ای", "حرفه‌ای", "اقتصادی", "ویژه")


def now() -> datetime:
    return datetime.now(UTC)


async def ensure_admin(session) -> None:
    user = await session.scalar(select(User).where(User.email == ADMIN_EMAIL))
    if user is None:
        user = User(
            email=ADMIN_EMAIL,
            full_name="Platform Admin",
            hashed_password=hash_password(ADMIN_PASSWORD),
            role="admin",
        )
        session.add(user)
    else:
        user.role = "admin"
        user.hashed_password = hash_password(ADMIN_PASSWORD)
    await session.flush()


async def ensure_categories(session) -> list:
    for name, slug in CATEGORIES:
        if await session.scalar(select(Category.id).where(Category.slug == slug)) is None:
            session.add(Category(name=name, slug=slug))
    await session.flush()
    return list(await session.scalars(select(Category.id)))


async def ensure_booths(session, count: int, pw_hash: str) -> list[Booth]:
    booths = []
    for i in range(1, count + 1):
        email = f"{VENDOR_PREFIX}{i}@example.com"
        user = await session.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                full_name=f"Seed Vendor {i}",
                hashed_password=pw_hash,
                role="vendor",
            )
            session.add(user)
            await session.flush()
        vendor = await session.scalar(select(Vendor).where(Vendor.user_id == user.id))
        if vendor is None:
            vendor = Vendor(user_id=user.id)
            session.add(vendor)
            await session.flush()
        slug = f"seed-booth-{i}"
        booth = await session.scalar(select(Booth).where(Booth.slug == slug))
        if booth is None:
            booth = Booth(
                vendor_id=vendor.id,
                name=f"Seed Booth {i}",
                slug=slug,
                description="غرفه‌ی نمونه برای تست بار",
                city=CITIES[i % len(CITIES)],
                is_active=True,
            )
            session.add(booth)
            await session.flush()
        booths.append(booth)
    return booths


async def ensure_products(session, booths, per_booth: int, category_ids, rng) -> None:
    for booth in booths:
        existing = set(
            await session.scalars(select(Product.name).where(Product.booth_id == booth.id))
        )
        rows = []
        for n in range(1, per_booth + 1):
            name = f"{rng.choice(NOUNS)} {rng.choice(VARIANTS)} {booth.slug[-2:].strip('-')}-{n}"
            if name in existing:
                continue
            existing.add(name)
            ts = now()
            rows.append(
                dict(
                    id=uuid4(),
                    booth_id=booth.id,
                    category_id=rng.choice(category_ids),
                    name=name,
                    description="محصول نمونه برای تست بار",
                    price=Decimal(rng.randint(5_000, 500_000)) / 100,
                    stock=rng.randint(0, 500),
                    is_active=True,
                    created_at=ts,
                    updated_at=ts,
                )
            )
        if rows:
            await session.execute(insert(Product.__table__), rows)

    # Give every product without a category (e.g. the old demo ones) a random one.
    uncategorized = list(
        await session.scalars(select(Product.id).where(Product.category_id.is_(None)))
    )
    if uncategorized:
        stmt = (
            update(Product.__table__)
            .where(Product.__table__.c.id == bindparam("b_id"))
            .values(category_id=bindparam("b_cat"))
        )
        await session.execute(
            stmt, [{"b_id": pid, "b_cat": rng.choice(category_ids)} for pid in uncategorized]
        )
    await session.commit()


async def ensure_customers(session, count: int, pw_hash: str) -> list:
    emails = [f"{CUSTOMER_PREFIX}{i}@example.com" for i in range(1, count + 1)]
    existing = set(await session.scalars(select(User.email).where(User.email.in_(emails))))
    rows = []
    for i, email in enumerate(emails, start=1):
        if email in existing:
            continue
        ts = now()
        rows.append(
            dict(
                id=uuid4(),
                email=email,
                full_name=f"Seed Customer {i}",
                hashed_password=pw_hash,
                role="user",
                is_active=True,
                created_at=ts,
                updated_at=ts,
            )
        )
    if rows:
        await session.execute(insert(User.__table__), rows)
    await session.commit()
    return list(
        await session.scalars(select(User.id).where(User.email.like(f"{CUSTOMER_PREFIX}%")))
    )


async def seed_orders(session, total: int, days: int, customers, rng) -> None:
    rows = (
        await session.execute(
            select(Product.id, Product.price)
            .join(Booth, Booth.id == Product.booth_id)
            .where(Product.is_active.is_(True), Booth.is_active.is_(True))
        )
    ).all()
    products = [(pid, price) for pid, price in rows]
    rng.shuffle(products)
    # Skewed popularity: a few products sell much more than the rest.
    cum_weights = list(itertools.accumulate(1 / (i + 1) ** 0.8 for i in range(len(products))))
    statuses = ["paid"] * 85 + ["cancelled"] * 15
    base = now()
    done = 0
    while done < total:
        size = min(BATCH, total - done)
        orders, items = [], []
        for _ in range(size):
            order_id = uuid4()
            created = base - timedelta(seconds=rng.randint(0, days * 86400))
            picked = {
                p[0]: p
                for p in rng.choices(
                    products,
                    cum_weights=cum_weights,
                    k=rng.choices((1, 2, 3, 4), (40, 30, 20, 10))[0],
                )
            }.values()
            order_total = Decimal("0.00")
            for product_id, price in picked:
                quantity = rng.randint(1, 3)
                items.append(
                    dict(
                        id=uuid4(),
                        order_id=order_id,
                        product_id=product_id,
                        quantity=quantity,
                        unit_price=price,
                    )
                )
                order_total += price * quantity
            orders.append(
                dict(
                    id=order_id,
                    user_id=rng.choice(customers),
                    status=rng.choice(statuses),
                    total_amount=order_total,
                    created_at=created,
                    updated_at=created,
                )
            )
        await session.execute(insert(Order.__table__), orders)
        await session.execute(insert(OrderItem.__table__), items)
        await session.commit()
        done += size
        print(f"  orders: {done}/{total}")


async def main(args: argparse.Namespace) -> None:
    if get_settings().is_production:
        raise SystemExit("Refusing to run a development script with ENVIRONMENT=production")
    rng = random.Random(20261205)
    seed_hash = hash_password(SEED_PASSWORD)

    async with session_factory() as session:
        await ensure_admin(session)
        category_ids = await ensure_categories(session)
        booths = await ensure_booths(session, args.booths, seed_hash)
        await session.commit()
        await ensure_products(session, booths, args.products_per_booth, category_ids, rng)
        customers = await ensure_customers(session, args.customers, seed_hash)

        seed_customers = select(User.id).where(User.email.like(f"{CUSTOMER_PREFIX}%"))
        existing_orders = await session.scalar(
            select(func.count()).select_from(Order).where(Order.user_id.in_(seed_customers))
        )
        if args.reset and existing_orders:
            print(f"Deleting {existing_orders} existing seed orders...")
            seed_order_ids = select(Order.id).where(Order.user_id.in_(seed_customers))
            await session.execute(delete(Payment).where(Payment.order_id.in_(seed_order_ids)))
            await session.execute(
                delete(Order.__table__).where(Order.__table__.c.user_id.in_(seed_customers))
            )
            await session.commit()
            existing_orders = 0

        if existing_orders:
            print(f"{existing_orders} seed orders already exist; skipping (use --reset).")
        else:
            print(f"Creating {args.orders} orders...")
            await seed_orders(session, args.orders, args.days, customers, rng)

        for table in ("orders", "order_items", "products", "categories"):
            await session.execute(text(f"ANALYZE {table}"))
        await session.commit()

        n_orders = await session.scalar(select(func.count()).select_from(Order))
        n_items = await session.scalar(select(func.count()).select_from(OrderItem))
        n_products = await session.scalar(select(func.count()).select_from(Product))
        first_booth = booths[0]

    print("\n=== Done ===")
    print(f"orders={n_orders} order_items={n_items} products={n_products}")
    print(f"Admin:  {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
    print(f"Vendor: {VENDOR_PREFIX}1@example.com / {SEED_PASSWORD}")
    print(f"Vendor 1 booth id: {first_booth.id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=int, default=100_000)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--booths", type=int, default=20)
    parser.add_argument("--products-per-booth", type=int, default=100)
    parser.add_argument("--customers", type=int, default=300)
    parser.add_argument("--reset", action="store_true")
    asyncio.run(main(parser.parse_args()))
