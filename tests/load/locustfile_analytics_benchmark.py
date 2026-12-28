"""Load test for the heavy analytics endpoints.

Tokens are obtained once at test start (Argon2 login is slow and we don't want
to measure it). The set of request variations is small and fixed, so the same
test can be replayed with and without a cache.

Environment variables (all optional):
  LOCUST_ADMIN_EMAIL, LOCUST_ADMIN_PASSWORD
  LOCUST_VENDOR_PASSWORD, LOCUST_VENDOR_COUNT  (seed vendors used for booth analytics)
  LOCUST_WAIT_MIN, LOCUST_WAIT_MAX             (think time between requests, seconds)
  LOCUST_ORDER_INTERVAL                        (seconds between background orders; 0 = off)
  LOCUST_CUSTOMER_EMAIL                        (account that places the background orders)
"""

import os
import random
from datetime import date, timedelta

import gevent
import httpx
from locust import HttpUser, between, events, task

API = "/api/v1"
ADMIN_EMAIL = os.getenv("LOCUST_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("LOCUST_ADMIN_PASSWORD", "AdminPassword123!")
VENDOR_PASSWORD = os.getenv("LOCUST_VENDOR_PASSWORD", "SeedPassword123!")
VENDOR_COUNT = int(os.getenv("LOCUST_VENDOR_COUNT", "5"))
WAIT_MIN = float(os.getenv("LOCUST_WAIT_MIN", "0.05"))
WAIT_MAX = float(os.getenv("LOCUST_WAIT_MAX", "0.2"))
ORDER_INTERVAL = float(os.getenv("LOCUST_ORDER_INTERVAL", "0"))
CUSTOMER_EMAIL = os.getenv("LOCUST_CUSTOMER_EMAIL", "seed-customer-1@example.com")

_today = date.today()
DATE_RANGES = [
    {},  # all time
    {"start_date": str(_today - timedelta(days=7)), "end_date": str(_today)},
    {"start_date": str(_today - timedelta(days=30)), "end_date": str(_today)},
    {"start_date": str(_today - timedelta(days=90)), "end_date": str(_today)},
]
TOP_LIMITS = (5, 10, 20)

# booths: list of (token, booth_id)
state: dict = {"admin_token": None, "booths": [], "writer": None, "orders_placed": 0}


def _login(client: httpx.Client, email: str, password: str) -> str:
    response = client.post(f"{API}/auth/login", json={"email": email, "password": password})
    response.raise_for_status()
    return response.json()["access_token"]


def _order_writer(host: str, token: str, product_ids: list[str], interval: float) -> None:
    """Places one order every `interval` seconds, so cached data really goes stale."""
    headers = {"Authorization": f"Bearer {token}"}
    with httpx.Client(base_url=host, timeout=30) as client:
        while True:
            gevent.sleep(interval)
            body = {"items": [{"product_id": random.choice(product_ids), "quantity": 1}]}
            try:
                response = client.post(f"{API}/orders", json=body, headers=headers)
                if response.status_code != 201:
                    continue
                payment = client.post(f"{API}/orders/{response.json()['id']}/pay", headers=headers)
                if payment.status_code != 200:
                    continue
                reference = payment.json()["reference"]
                done = client.post(f"{API}/payments/fake/{reference}/complete")
                if done.status_code == 200:
                    state["orders_placed"] += 1
            except httpx.HTTPError:
                pass


@events.test_start.add_listener
def prepare(environment, **kwargs):
    try:
        with httpx.Client(base_url=environment.host, timeout=30) as client:
            state["admin_token"] = _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
            state["booths"] = []
            for i in range(1, VENDOR_COUNT + 1):
                token = _login(client, f"seed-vendor-{i}@example.com", VENDOR_PASSWORD)
                response = client.get(
                    f"{API}/booths/me", headers={"Authorization": f"Bearer {token}"}
                )
                response.raise_for_status()
                items = response.json()["items"]
                if items:
                    state["booths"].append((token, items[0]["id"]))
            if not state["booths"]:
                raise RuntimeError("No seed vendor booths found; run scripts/seed_load_data.py")

            if ORDER_INTERVAL > 0:
                customer_token = _login(client, CUSTOMER_EMAIL, VENDOR_PASSWORD)
                response = client.get(f"{API}/products", params={"size": 100})
                response.raise_for_status()
                product_ids = [p["id"] for p in response.json()["items"] if p["stock"] >= 30]
                if not product_ids:
                    raise RuntimeError("No products with enough stock for background orders")
                state["orders_placed"] = 0
                state["writer"] = gevent.spawn(
                    _order_writer, environment.host, customer_token, product_ids, ORDER_INTERVAL
                )
    except Exception as exc:
        print(f"[locust] setup failed: {exc}")
        if environment.runner:
            environment.runner.quit()


@events.test_stop.add_listener
def finish(environment, **kwargs):
    if state["writer"] is not None:
        state["writer"].kill()
        state["writer"] = None
        print(f"[locust] background orders placed: {state['orders_placed']}")


class AnalyticsUser(HttpUser):
    wait_time = between(WAIT_MIN, WAIT_MAX)

    def on_start(self):
        self.admin_headers = {"Authorization": f"Bearer {state['admin_token']}"}

    @task
    def platform_sales(self):
        self.client.get(
            f"{API}/analytics/platform",
            params=random.choice(DATE_RANGES),
            headers=self.admin_headers,
            name="GET /analytics/platform",
        )

    @task
    def top_products(self):
        params = {"limit": random.choice(TOP_LIMITS), **random.choice(DATE_RANGES)}
        self.client.get(
            f"{API}/analytics/top-products",
            params=params,
            headers=self.admin_headers,
            name="GET /analytics/top-products",
        )

    @task
    def sales_by_category(self):
        self.client.get(
            f"{API}/analytics/sales-by-category",
            params=random.choice(DATE_RANGES),
            headers=self.admin_headers,
            name="GET /analytics/sales-by-category",
        )

    @task
    def booth_sales(self):
        token, booth_id = random.choice(state["booths"])
        self.client.get(
            f"{API}/booths/{booth_id}/analytics/sales",
            params=random.choice(DATE_RANGES),
            headers={"Authorization": f"Bearer {token}"},
            name="GET /booths/{id}/analytics/sales",
        )
