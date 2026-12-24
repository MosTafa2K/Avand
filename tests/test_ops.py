import logging

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from tests.conftest import API


async def test_each_request_is_logged_once(client, caplog):
    logger = logging.getLogger("app.middleware")
    logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.INFO):
            await client.get(f"{API}/health", headers={"X-Request-ID": "bad id\twith spaces"})
    finally:
        logger.removeHandler(caplog.handler)
    records = {id(r): r for r in caplog.records if r.name == "app.middleware"}
    assert [r.levelno for r in records.values()] == [logging.INFO]


async def test_ready_and_metrics(client):
    assert (await client.get(f"{API}/ready")).status_code == 200
    body = (await client.get("/metrics")).text
    assert "avand_http_requests_total" in body


def test_production_refuses_unsafe_settings():
    with pytest.raises(ValidationError, match="Unsafe production configuration"):
        Settings(environment="production", secret_key="replace-" + "x" * 40, debug=True)
