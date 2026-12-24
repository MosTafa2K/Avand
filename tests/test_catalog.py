from tests.conftest import API


async def test_only_the_owner_can_change_booth_and_product(client, shop):
    other = shop.buyer.headers
    booth, product = shop.booth["id"], shop.product["id"]
    for method, path, body in (
        ("patch", f"/booths/{booth}", {"name": "Mine now"}),
        ("delete", f"/booths/{booth}", None),
        ("patch", f"/products/{product}", {"price": "1"}),
        ("delete", f"/products/{product}", None),
        ("post", f"/products/{product}/stock", {"delta": 5}),
        ("post", f"/products/booths/{booth}", {"name": "Spam", "price": "1"}),
        ("get", f"/products/me/booths/{booth}", None),
        ("get", f"/booths/{booth}/analytics/sales", None),
    ):
        response = await client.request(method, API + path, headers=other, json=body)
        assert response.status_code == 403, (method, path, response.text)


async def test_filters_that_used_to_fail(client, shop):
    for query in ("city=Tehran", "min_rating=1", "city=Tehran&min_rating=1", "search=%25"):
        response = await client.get(f"{API}/products?{query}")
        assert response.status_code == 200, (query, response.text)
    assert (await client.get(f"{API}/products?city=Tehran")).json()["total"] == 1
    assert (await client.get(f"{API}/products?search=%25")).json()["total"] == 0


async def test_deactivated_booth_is_hidden(client, shop):
    await client.patch(
        f"{API}/booths/{shop.booth['id']}", headers=shop.vendor.headers, json={"is_active": False}
    )
    assert (await client.get(f"{API}/products/{shop.product['id']}")).status_code == 404
    assert (await client.get(f"{API}/products")).json()["total"] == 0
    assert (await client.get(f"{API}/booths?only_active=false")).json()["total"] == 0
    mine = await client.get(f"{API}/booths/me", headers=shop.vendor.headers)
    assert mine.json()["total"] == 1
    assert (await shop.order()).status_code == 404


async def test_delete_keeps_order_history(client, shop):
    order = (await shop.order()).json()
    booth = await client.delete(f"{API}/booths/{shop.booth['id']}", headers=shop.vendor.headers)
    assert booth.status_code == 409
    product = await client.delete(
        f"{API}/products/{shop.product['id']}", headers=shop.vendor.headers
    )
    assert product.status_code == 204
    assert (await client.get(f"{API}/products/{shop.product['id']}")).status_code == 404
    history = await client.get(f"{API}/orders/{order['id']}", headers=shop.buyer.headers)
    assert len(history.json()["items"]) == 1


async def test_delete_booth_without_orders(client, shop):
    response = await client.delete(f"{API}/booths/{shop.booth['id']}", headers=shop.vendor.headers)
    assert response.status_code == 204, response.text
    assert (await client.get(f"{API}/products")).json()["total"] == 0


async def test_unusable_slug_is_rejected(client, shop):
    response = await client.post(
        f"{API}/booths", headers=shop.vendor.headers, json={"name": "!!", "city": "Tehran"}
    )
    assert response.status_code == 422


async def test_stock_adjustment_cannot_go_negative(client, shop):
    url = f"{API}/products/{shop.product['id']}/stock"
    assert (
        await client.post(url, headers=shop.vendor.headers, json={"delta": 3})
    ).json()["stock"] == 8
    response = await client.post(url, headers=shop.vendor.headers, json={"delta": -9})
    assert response.status_code == 409


async def test_only_buyers_can_review_once(client, shop):
    url = f"{API}/products/{shop.product['id']}/reviews"
    body = {"rating": 4}
    response = await client.post(url, headers=shop.buyer.headers, json=body)
    assert response.status_code == 403
    await shop.pay((await shop.order()).json()["id"])
    assert (await client.post(url, headers=shop.buyer.headers, json=body)).status_code == 201
    assert (await client.post(url, headers=shop.buyer.headers, json=body)).status_code == 409
    assert (await client.get(url)).json()["total"] == 1
