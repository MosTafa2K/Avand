from collections import defaultdict
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import invalidate_sales
from app.models.booth import Booth
from app.models.order import SALE_STATUS, Order, OrderItem
from app.models.product import Product
from app.repositories.orders import OrderRepository
from app.schemas.order import OrderCreate


class ProductUnavailableError(Exception):
    pass


class InsufficientStockError(Exception):
    pass


class OrderService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.orders = OrderRepository(session)

    async def list_for_user(
        self,
        user_id: UUID,
        page: int,
        size: int,
        product_search: str | None = None,
    ):
        return await self.orders.list_for_user(user_id, page, size, product_search)

    async def create_order(self, user_id: UUID, order_data: OrderCreate):
        quantities: dict[UUID, int] = defaultdict(int)
        for item in order_data.items:
            quantities[item.product_id] += item.quantity
        products = list(
            await self.session.scalars(
                select(Product)
                .join(Booth, Booth.id == Product.booth_id)
                .where(
                    Product.id.in_(list(quantities)),
                    Product.is_active.is_(True),
                    Booth.is_active.is_(True),
                )
                .order_by(Product.id)
                .with_for_update(of=Product)
            )
        )
        if len(products) != len(quantities):
            raise ProductUnavailableError("One or more products are unavailable")

        for product in products:
            if product.stock < quantities[product.id]:
                raise InsufficientStockError(f"Not enough stock for {product.name!r}")
        items: list[OrderItem] = []
        total = Decimal("0.00")
        for product in products:
            quantity = quantities[product.id]
            product.stock -= quantity
            items.append(
                OrderItem(
                    product_id=product.id,
                    quantity=quantity,
                    unit_price=product.price,
                )
            )
            total += product.price * quantity
        order = Order(user_id=user_id, status=SALE_STATUS, total_amount=total, items=items)
        self.session.add(order)
        await self.session.commit()
        await invalidate_sales({product.booth_id for product in products})
        return order
