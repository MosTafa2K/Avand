"""Payment providers.

To sell for real, add a class with the same methods for your gateway, register it in
get_provider(), and verify every callback with the gateway before trusting it.
"""

import hashlib
import hmac
from decimal import Decimal
from typing import Protocol
from uuid import UUID, uuid4

from app.core.config import Settings


class PaymentsDisabledError(Exception):
    pass


class PaymentProvider(Protocol):
    name: str

    async def create_payment(self, order_id: UUID, amount: Decimal) -> tuple[str, str]:
        """Return (provider reference, URL the customer pays at)."""
        ...

    async def refund(self, reference: str, amount: Decimal) -> None:
        """Must be idempotent for the same reference."""
        ...


class FakeProvider:
    """No money moves. For development and tests."""

    name = "fake"

    def __init__(self, settings: Settings):
        self.prefix = settings.api_v1_prefix

    async def create_payment(self, order_id: UUID, amount: Decimal) -> tuple[str, str]:
        reference = f"fake-{uuid4().hex}"
        return reference, f"{self.prefix}/payments/fake/{reference}/complete"

    async def refund(self, reference: str, amount: Decimal) -> None:
        return None


def get_provider(settings: Settings) -> PaymentProvider:
    if settings.payment_provider == "fake" and not settings.is_production:
        return FakeProvider(settings)
    raise PaymentsDisabledError("Online payment is not configured")


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def valid_signature(body: bytes, signature: str, secret: str) -> bool:
    return bool(secret) and hmac.compare_digest(sign(body, secret).encode(), signature.encode())
