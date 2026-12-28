from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ProductCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    price: Decimal = Field(ge=0, le=Decimal("99999999.99"), max_digits=12, decimal_places=2)
    stock: int = Field(default=0, ge=0, le=1_000_000_000)
    category_id: UUID | None = None


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    price: Decimal | None = Field(
        default=None, ge=0, le=Decimal("99999999.99"), max_digits=12, decimal_places=2)
    stock: int | None = Field(default=None, ge=0, le=1_000_000_000)
    is_active: bool | None = None
    category_id: UUID | None = None


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    booth_id: UUID
    category_id: UUID | None
    name: str
    description: str | None
    price: Decimal
    stock: int
    is_active: bool
    average_rating: float = Field(default=0, ge=0, le=5)
    sold_count: int = Field(default=0, ge=0)
    created_at: datetime
    updated_at: datetime


class StockAdjust(BaseModel):
    delta: int = Field(ge=-1_000_000, le=1_000_000)


class ReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


class ReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID
    rating: int
    comment: str | None
    created_at: datetime
