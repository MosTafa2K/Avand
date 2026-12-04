from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, OrderItem
from app.models.product import Product


class AnalyticsRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_booth_sales(
        self,
        booth_id: UUID,
        start_date: datetime,
        end_date: datetime,
    ):
        date_conditions = []
        per_orders = (
            select(
                OrderItem.order_id.label("order_id"),
                func.sum(OrderItem.quantity).label("items_sold"),
                func.sum(OrderItem.quantity * OrderItem.unit_price).label("revenue"),
            )
            .join(Product, Product.id == OrderItem.product_id)
            .join(Order, Order.id == OrderItem.order_id)
            .where(Product.booth_id == booth_id)
            .group_by(OrderItem.order_id)
        )
        if start_date is not None:
            date_conditions.append(Order.created_at >= start_date)

        if end_date is not None:
            date_conditions.append(Order.created_at < end_date)
        per_order = per_orders.where(*date_conditions).subquery()
        stmt = select(
            func.count(per_order.c.order_id).label("total_orders"),
            func.coalesce(func.sum(per_order.c.items_sold), 0).label("total_items_sold"),
            func.coalesce(func.sum(per_order.c.revenue), Decimal("0.00")).label("total_revenue"),
            func.coalesce(func.avg(per_order.c.revenue), Decimal("0.00")).label(
                "average_order_value"
            ),
        )

        result = await self.session.execute(stmt)
        return dict(result.mappings().one())

    async def get_platform_sales(
        self,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ):
        per_order = (
        select(
            Order.id.label("order_id"),
            func.sum(OrderItem.quantity).label("items_sold"),
            func.sum(
                OrderItem.quantity * OrderItem.unit_price
            ).label("revenue"),
        )
        .join(OrderItem, OrderItem.order_id == Order.id)
        .group_by(Order.id)
    )

        if start_date is not None:
            per_order = per_order.where(Order.created_at >= start_date)

        if end_date is not None:
            per_order = per_order.where(Order.created_at < end_date)

        per_order = per_order.subquery()

        stmt = select(
            func.count(per_order.c.order_id).label("total_orders"),
            func.coalesce(
                func.sum(per_order.c.items_sold), 0
            ).label("total_items_sold"),
            func.coalesce(
                func.sum(per_order.c.revenue), Decimal("0.00")
            ).label("total_revenue"),
            func.coalesce(
                func.avg(per_order.c.revenue), Decimal("0.00")
            ).label("average_order_value"),
        )

        result = await self.session.execute(stmt)
        return dict(result.mappings().one())
