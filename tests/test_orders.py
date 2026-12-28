import asyncio
import json

from app.db import session_factory
from app.services.orders import OrderService
from app.services.payments import sign
from tests.conftest import API, sql


async def platform_orders(client, shop) -> int:
    response = await client.get(f"{API}/analytics/platform", headers=shop.admin.headers)
    return response.json()["total_orders"]


async def expire_all() -> int:
    await sql("UPDATE orders SET expires_at = now() - interval '1 minute'")
    async with session_factory() as session:
        return await OrderService(session).expire_unpaid()


async def test_order_is_a_sale_only_after_payment(client, shop):
    order = (await shop.order(2)).json()
    assert order["status"] == "pending_payment"
    assert await shop.stock() == 3
    assert await platform_orders(client, shop) == 0
    await shop.pay(order["id"])
    paid = await client.get(f"{API}/orders/{order['id']}", headers=shop.buyer.headers)
    assert paid.json()["status"] == "paid"
    assert await platform_orders(client, shop) == 1


async def test_concurrent_orders_never_oversell(client, shop):
    responses = await asyncio.gather(*[shop.order() for _ in range(12)])
    assert sorted(r.status_code for r in responses) == [201] * 5 + [409] * 7
    assert await shop.stock() == 0


async def test_idempotency_key_creates_one_order(client, shop):
    responses = await asyncio.gather(*[shop.order(key="key-12345") for _ in range(4)])
    assert {r.status_code for r in responses} == {201}
    assert len({r.json()["id"] for r in responses}) == 1
    assert await shop.stock() == 4
    assert (await shop.order(2, key="key-12345")).status_code == 409


async def test_cancel_restocks_once(client, shop):
    order_id = (await shop.order(2)).json()["id"]
    url = f"{API}/orders/{order_id}/cancel"
    responses = await asyncio.gather(
        *[client.post(url, headers=shop.buyer.headers) for _ in range(3)]
    )
    assert {r.status_code for r in responses} == {200}
    assert await shop.stock() == 5


async def test_unpaid_order_expires(client, shop):
    await shop.order(2)
    assert await expire_all() == 1
    assert await shop.stock() == 5
    assert await expire_all() == 0


async def test_late_payment_needs_refund(client, shop):
    order_id = (await shop.order()).json()["id"]
    pay = await client.post(f"{API}/orders/{order_id}/pay", headers=shop.buyer.headers)
    await expire_all()
    result = await client.post(f"{API}/payments/fake/{pay.json()['reference']}/complete")
    assert result.json()["status"] == "refund_required"
    refunded = await client.post(
        f"{API}/payments/{result.json()['id']}/refund", headers=shop.admin.headers
    )
    assert refunded.json()["status"] == "refunded"


async def test_webhook_checks_signature_amount_and_repeats(client, shop):
    order_id = (await shop.order()).json()["id"]
    payment = (
        await client.post(f"{API}/orders/{order_id}/pay", headers=shop.buyer.headers)
    ).json()

    async def send(amount, secret="test-webhook-secret"):
        body = json.dumps(
            {"reference": payment["reference"], "status": "succeeded", "amount": amount}
        ).encode()
        return await client.post(
            f"{API}/payments/webhook", content=body, headers={"X-Signature": sign(body, secret)}
        )

    assert (await send("10.00", "wrong")).status_code == 401
    assert (await send("1.00")).status_code == 400
    assert (await send("10.00")).json()["status"] == "succeeded"
    assert (await send("10.00")).json()["status"] == "succeeded"
    assert await platform_orders(client, shop) == 1


async def test_refund_is_admin_only_and_removes_the_sale(client, shop):
    order_id = (await shop.order()).json()["id"]
    await shop.pay(order_id)
    url = f"{API}/orders/{order_id}/refund"
    assert (await client.post(url, headers=shop.buyer.headers, json={})).status_code == 403
    response = await client.post(url, headers=shop.admin.headers, json={"restock": True})
    assert response.json()["status"] == "refunded"
    assert await shop.stock() == 5
    assert await platform_orders(client, shop) == 0


async def test_users_cannot_touch_each_others_orders(client, shop):
    order_id = (await shop.order()).json()["id"]
    for method, path in (("get", ""), ("post", "/pay"), ("post", "/cancel")):
        response = await client.request(
            method, f"{API}/orders/{order_id}{path}", headers=shop.vendor.headers
        )
        assert response.status_code == 404
