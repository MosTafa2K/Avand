"""Tests run against a real PostgreSQL database that is wiped on every run.

Set TEST_DATABASE_URL to a database whose name ends with "_test".
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
TEST_DB = os.getenv(
    "TEST_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/avand_test"
)
if not (make_url(TEST_DB).database or "").endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must point to a database ending with _test")

# Set everything explicitly so a developer's .env cannot change test behaviour.
os.environ.update(
    ENVIRONMENT="test",
    DEBUG="false",
    API_V1_PREFIX="/api/v1",
    SECRET_KEY="test-secret-key-that-is-long-enough-for-tests",
    DATABASE_URL=TEST_DB,
    CACHE_MODE="off",
    RATE_LIMIT_ENABLED="true",
    RATE_LIMIT_BACKEND="memory",
    LOGIN_MAX_ATTEMPTS="5",
    LOGIN_MAX_ATTEMPTS_PER_IP="30",
    REGISTER_MAX_PER_IP="1000",
    PAYMENT_PROVIDER="fake",
    PAYMENT_WEBHOOK_SECRET="test-webhook-secret",
    PAYMENT_TIMEOUT_MINUTES="15",
    ORDER_EXPIRY_CHECK_SECONDS="0",
    METRICS_TOKEN="",
)

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core import ratelimit  # noqa: E402
from app.db import engine, session_factory  # noqa: E402
from app.main import app  # noqa: E402

API = "/api/v1"
PASSWORD = "password123"


@pytest.fixture(scope="session", autouse=True)
def schema():
    """Build the schema from the migrations, so they are tested too."""
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine

    async def wipe():
        eng = create_async_engine(TEST_DB)
        async with eng.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await eng.dispose()

    asyncio.run(wipe())
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True)


@pytest.fixture(autouse=True)
async def clean_state(schema):
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE users, categories CASCADE"))
    ratelimit.clear_memory()
    yield
    await engine.dispose()  # each test has its own event loop


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def sql(statement: str, **params):
    async with session_factory() as session:
        await session.execute(text(statement), params)
        await session.commit()


class Actor:
    def __init__(self, email: str, tokens: dict):
        self.email = email
        self.tokens = tokens

    @property
    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.tokens['access_token']}"}


@pytest.fixture
def make_user(client):
    async def make(email: str, role: str = "user") -> Actor:
        response = await client.post(
            f"{API}/auth/register",
            json={"email": email, "full_name": "Test", "password": PASSWORD},
        )
        assert response.status_code == 201, response.text
        if role != "user":
            await sql("UPDATE users SET role = :r WHERE email = :e", r=role, e=email)
        response = await client.post(
            f"{API}/auth/login", json={"email": email, "password": PASSWORD}
        )
        assert response.status_code == 200, response.text
        return Actor(email, response.json())

    return make


@pytest.fixture
async def shop(client, make_user):
    """A vendor with one booth and one product (stock 5), plus a buyer and an admin."""
    vendor = await make_user("vendor@example.com")
    buyer = await make_user("buyer@example.com")
    admin = await make_user("admin@example.com", role="admin")
    booth = (
        await client.post(
            f"{API}/booths", headers=vendor.headers, json={"name": "Shop", "city": "Tehran"}
        )
    ).json()
    product = (
        await client.post(
            f"{API}/products/booths/{booth['id']}",
            headers=vendor.headers,
            json={"name": "Honey", "price": "10.00", "stock": 5},
        )
    ).json()

    class Shop:
        pass

    s = Shop()
    s.vendor, s.buyer, s.admin, s.booth, s.product = vendor, buyer, admin, booth, product

    async def stock() -> int:
        r = await client.get(f"{API}/products/me/booths/{booth['id']}", headers=vendor.headers)
        return r.json()["items"][0]["stock"]

    async def order(quantity: int = 1, who=buyer, key: str | None = None):
        headers = dict(who.headers)
        if key:
            headers["Idempotency-Key"] = key
        return await client.post(
            f"{API}/orders",
            headers=headers,
            json={"items": [{"product_id": product["id"], "quantity": quantity}]},
        )

    async def pay(order_id: str, who=buyer):
        payment = (await client.post(f"{API}/orders/{order_id}/pay", headers=who.headers)).json()
        done = await client.post(f"{API}/payments/fake/{payment['reference']}/complete")
        assert done.status_code == 200, done.text
        return payment

    s.stock, s.order, s.pay = stock, order, pay
    return s
