from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.order import SALE_STATUS, Order, OrderItem
from app.models.product import Product


class AnalyticsRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _apply_dates(stmt: Select, start: datetime | None, end: datetime | None) -> Select:
        if start is not None:
            stmt = stmt.where(Order.created_at >= start)
        if end is not None:
            stmt = stmt.where(Order.created_at < end)
        return stmt

    async def _totals(self, per_order) -> dict:
        stmt = select(
            func.count(per_order.c.order_id).label("total_orders"),
            func.coalesce(func.sum(per_order.c.items_sold), 0).label("total_items_sold"),
            func.coalesce(func.sum(per_order.c.revenue), 0).label("total_revenue"),
            func.coalesce(func.avg(per_order.c.revenue), 0).label("average_order_value"),
        )
        result = await self.session.execute(stmt)
        return dict(result.mappings().one())

    async def get_booth_sales(
        self, booth_id: UUID, start_date: datetime | None, end_date: datetime | None
    ) -> dict:
        stmt = (
            select(
                OrderItem.order_id.label("order_id"),
                func.sum(OrderItem.quantity).label("items_sold"),
                func.sum(OrderItem.quantity * OrderItem.unit_price).label("revenue"),
            )
            .join(Product, Product.id == OrderItem.product_id)
            .join(Order, Order.id == OrderItem.order_id)
            .where(Product.booth_id == booth_id, Order.status == SALE_STATUS)
        )
        per_order = self._apply_dates(stmt, start_date, end_date).group_by(OrderItem.order_id)
        return await self._totals(per_order.subquery())

    async def get_platform_sales(
        self, start_date: datetime | None = None, end_date: datetime | None = None
    ) -> dict:
        stmt = (
            select(
                Order.id.label("order_id"),
                func.sum(OrderItem.quantity).label("items_sold"),
                func.sum(OrderItem.quantity * OrderItem.unit_price).label("revenue"),
            )
            .join(OrderItem, OrderItem.order_id == Order.id)
            .where(Order.status == SALE_STATUS)
        )
        per_order = self._apply_dates(stmt, start_date, end_date).group_by(Order.id)
        return await self._totals(per_order.subquery())
    
    async def get_top_products(
        self,
        limit: int,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> list[dict]:
        units = func.sum(OrderItem.quantity).label("units_sold")
        revenue = func.sum(OrderItem.quantity * OrderItem.unit_price).label("revenue")
        stmt = (
            select(
                Product.id.label("product_id"),
                Product.name,
                Product.booth_id,
                units,
                revenue,
            )
            .select_from(OrderItem)
            .join(Order, Order.id == OrderItem.order_id)
            .join(Product, Product.id == OrderItem.product_id)
            .where(Order.status == SALE_STATUS)
        )
        stmt = (
            self._apply_dates(stmt, start_date, end_date)
            .group_by(Product.id, Product.name, Product.booth_id)
            .order_by(units.desc(), Product.id)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return [dict(row) for row in result.mappings().all()]

    async def get_sales_by_category(
        self,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> list[dict]:
        revenue = func.sum(OrderItem.quantity * OrderItem.unit_price).label("revenue")
        stmt = (
            select(
                Category.id.label("category_id"),
                func.coalesce(Category.name, "بدون دسته‌بندی").label("category_name"),
                func.count(func.distinct(Order.id)).label("total_orders"),
                func.sum(OrderItem.quantity).label("items_sold"),
                revenue,
            )
            .select_from(OrderItem)
            .join(Order, Order.id == OrderItem.order_id)
            .join(Product, Product.id == OrderItem.product_id)
            .outerjoin(Category, Category.id == Product.category_id)
            .where(Order.status == SALE_STATUS)
        )
        stmt = (
            self._apply_dates(stmt, start_date, end_date)
            .group_by(Category.id, Category.name)
            .order_by(revenue.desc())
        )
        result = await self.session.execute(stmt)
        return [dict(row) for row in result.mappings().all()]