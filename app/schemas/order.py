from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class OrderItemCreate(BaseModel):
    product_id: UUID
    quantity: int = Field(ge=1, le=100)


class OrderCreate(BaseModel):
    items: list[OrderItemCreate] = Field(min_length=1, max_length=50)


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID
    quantity: int = Field(ge=1)
    unit_price: Decimal


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    total_amount: Decimal
    expires_at: datetime | None
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemRead]


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    provider: str
    reference: str
    payment_url: str
    amount: Decimal
    status: str
    created_at: datetime


class PaymentWebhook(BaseModel):
    reference: str = Field(min_length=1, max_length=128)
    status: Literal["succeeded", "failed"]
    amount: Decimal


class RefundRequest(BaseModel):
    restock: bool = False  # set true only if the goods are back in stock
