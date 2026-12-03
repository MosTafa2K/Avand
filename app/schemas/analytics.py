from decimal import Decimal

from pydantic import BaseModel, field_serializer


class BoothSalesAnalytics(BaseModel):
    total_orders: int
    total_items_sold: int
    total_revenue: Decimal
    average_order_value: Decimal

    @field_serializer("average_order_value")
    def serialize_average_order_value(self, value: Decimal) -> float:
        "Constraint average_order_value value to 2 decimal places"
        return float(round(value, 2))
