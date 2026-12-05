from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, field_serializer


class BoothSalesAnalytics(BaseModel):
    total_orders: int
    total_items_sold: int
    total_revenue: Decimal
    average_order_value: Decimal

    @field_serializer("average_order_value")
    def serialize_average_order_value(self, value: Decimal) -> float:
        "Constraint average_order_value value to 2 decimal places for booths"
        return float(round(value, 2))

    @field_serializer("total_revenue")
    def serialize_total_revenue(self, value: Decimal) -> float:
        return float(value)


class PlatformSalesAnalytics(BaseModel):
    total_orders: int
    total_items_sold: int
    total_revenue: Decimal
    average_order_value: Decimal

    @field_serializer("average_order_value")
    def serialize_average_order_value(self, value: Decimal) -> float:
        "Constraint average_order_value value to 2 decimal places for platform"
        return float(round(value, 2))

    @field_serializer("total_revenue")
    def serialize_total_revenue(self, value: Decimal) -> float:
        return float(value)


class TopProduct(BaseModel):
    product_id: UUID
    name: str
    booth_id: UUID
    units_sold: int
    revenue: float


class CategorySales(BaseModel):
    category_id: UUID | None
    category_name: str
    total_orders: int
    items_sold: int
    revenue: float
