import hashlib
import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.cache import invalidate_sales
from app.core.config import get_settings
from app.core.metrics import PAYMENTS_NEEDING_REFUND
from app.models.booth import Booth
from app.models.order import (
    MAX_ORDER_TOTAL,
    Order,
    OrderItem,
    OrderStatus,
    Payment,
    PaymentStatus,
)
from app.models.product import Product
from app.repositories.orders import OrderRepository
from app.schemas.order import OrderCreate
from app.services.payments import get_provider

logger = logging.getLogger(__name__)


class ProductUnavailableError(Exception):
    pass


class InsufficientStockError(Exception):
    pass


class OrderNotFoundError(Exception):
    pass


class OrderStateError(Exception):
    pass


class AmountMismatchError(Exception):
    pass


class OrderService:
    """Every status change locks the order row first, so transitions cannot race."""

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

    async def get(self, order_id: UUID, user_id: UUID | None = None, lock: bool = False) -> Order:
        query = select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
        if user_id is not None:
            query = query.where(Order.user_id == user_id)
        if lock:
            query = query.with_for_update()
        order = await self.session.scalar(query.execution_options(populate_existing=True))
        if order is None:
            raise OrderNotFoundError("Order not found")
        return order

    async def _by_key(self, user_id: UUID, key: str, request_hash: str) -> Order | None:
        order = await self.session.scalar(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.user_id == user_id, Order.idempotency_key == key)
        )
        if order is not None and order.request_hash != request_hash:
            raise OrderStateError("This Idempotency-Key was used for a different order")
        return order

    async def create_order(
        self, user_id: UUID, order_data: OrderCreate, idempotency_key: str | None = None
    ) -> Order:
        """Reserve stock and create an order that waits for payment."""
        quantities: dict[UUID, int] = defaultdict(int)
        for item in order_data.items:
            quantities[item.product_id] += item.quantity
        request_hash = hashlib.sha256(
            ",".join(f"{p}:{q}" for p, q in sorted(quantities.items())).encode()
        ).hexdigest()
        if idempotency_key:
            existing = await self._by_key(user_id, idempotency_key, request_hash)
            if existing:
                return existing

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
                .execution_options(populate_existing=True)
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
                OrderItem(product_id=product.id, quantity=quantity, unit_price=product.price)
            )
            total += product.price * quantity
        if total > MAX_ORDER_TOTAL:
            await self.session.rollback()
            raise OrderStateError("Order total is too large")
        order = Order(
            user_id=user_id,
            status=OrderStatus.PENDING_PAYMENT,
            total_amount=total,
            items=items,
            expires_at=datetime.now(UTC)
            + timedelta(minutes=get_settings().payment_timeout_minutes),
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        self.session.add(order)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            if idempotency_key:  # the same request arrived twice at once
                existing = await self._by_key(user_id, idempotency_key, request_hash)
                if existing:
                    return existing
            raise
        return order

    async def _restock(self, order: Order) -> None:
        for item in sorted(order.items, key=lambda i: i.product_id):
            await self.session.execute(
                update(Product)
                .where(Product.id == item.product_id)
                .values(stock=Product.stock + item.quantity)
            )

    async def _invalidate(self, order: Order) -> None:
        booth_ids = await self.session.scalars(
            select(Product.booth_id).where(Product.id.in_([i.product_id for i in order.items]))
        )
        await invalidate_sales(set(booth_ids))

    async def cancel(self, order_id: UUID, user_id: UUID) -> Order:
        order = await self.get(order_id, user_id, lock=True)
        if order.status == OrderStatus.CANCELLED:
            return order
        if order.status != OrderStatus.PENDING_PAYMENT:
            raise OrderStateError("Only an unpaid order can be cancelled")
        order.status = OrderStatus.CANCELLED
        await self._restock(order)
        await self.session.commit()
        return order

    async def expire_unpaid(self, limit: int = 200) -> int:
        orders = list(
            await self.session.scalars(
                select(Order)
                .options(selectinload(Order.items))
                .where(
                    Order.status == OrderStatus.PENDING_PAYMENT,
                    Order.expires_at < datetime.now(UTC),
                )
                .order_by(Order.expires_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        for order in orders:
            order.status = OrderStatus.CANCELLED
        # One product order for all restocks, to avoid deadlocks.
        returned: dict[UUID, int] = defaultdict(int)
        for order in orders:
            for item in order.items:
                returned[item.product_id] += item.quantity
        for product_id, quantity in sorted(returned.items()):
            await self.session.execute(
                update(Product)
                .where(Product.id == product_id)
                .values(stock=Product.stock + quantity)
            )
        await self.session.commit()
        return len(orders)

    async def start_payment(self, order_id: UUID, user_id: UUID) -> Payment:
        provider = get_provider(get_settings())
        order = await self.get(order_id, user_id, lock=True)
        if order.status != OrderStatus.PENDING_PAYMENT:
            raise OrderStateError(f"Order is {order.status}")
        if order.expires_at and order.expires_at <= datetime.now(UTC):
            raise OrderStateError("Order has expired")
        payment = await self.session.scalar(
            select(Payment).where(
                Payment.order_id == order.id, Payment.status == PaymentStatus.PENDING
            )
        )
        if payment is None:
            reference, url = await provider.create_payment(order.id, order.total_amount)
            payment = Payment(
                order_id=order.id,
                provider=provider.name,
                reference=reference,
                payment_url=url,
                amount=order.total_amount,
            )
            self.session.add(payment)
        await self.session.commit()
        return payment

    async def _payment(self, condition) -> Payment:
        """Find a payment, lock its order, then re-read the payment."""
        order_id = await self.session.scalar(select(Payment.order_id).where(condition))
        if order_id is None:
            raise OrderNotFoundError("Payment not found")
        await self.get(order_id, lock=True)
        return await self.session.scalar(
            select(Payment).where(condition).execution_options(populate_existing=True)
        )

    async def apply_payment_result(self, reference: str, status: str, amount: Decimal) -> Payment:
        """Handle a verified gateway callback. Safe to receive more than once."""
        payment = await self._payment(Payment.reference == reference)
        if amount != payment.amount:
            raise AmountMismatchError("Amount does not match the payment")
        if payment.status not in (PaymentStatus.PENDING, PaymentStatus.FAILED):
            await self.session.commit()
            return payment
        if status == "failed":
            payment.status = PaymentStatus.FAILED
            await self.session.commit()
            return payment
        order = await self.get(payment.order_id)
        if order.status != OrderStatus.PENDING_PAYMENT:
            payment.status = PaymentStatus.REFUND_REQUIRED
            await self.session.commit()
            PAYMENTS_NEEDING_REFUND.inc()
            logger.error("payment %s needs a refund: order is %s", payment.id, order.status)
            return payment
        payment.status = PaymentStatus.SUCCEEDED
        order.status = OrderStatus.PAID
        await self.session.commit()
        await self._invalidate(order)
        return payment

    async def refund_order(self, order_id: UUID, restock: bool) -> Order:
        provider = get_provider(get_settings())
        order = await self.get(order_id, lock=True)
        if order.status == OrderStatus.REFUNDED:
            return order
        if order.status != OrderStatus.PAID:
            raise OrderStateError("Only a paid order can be refunded")
        payment = await self.session.scalar(
            select(Payment).where(
                Payment.order_id == order.id, Payment.status == PaymentStatus.SUCCEEDED
            )
        )
        if payment is None:
            raise OrderStateError("No payment is recorded for this order; refund it manually")
        await provider.refund(payment.reference, payment.amount)
        payment.status = PaymentStatus.REFUNDED
        order.status = OrderStatus.REFUNDED
        if restock:
            await self._restock(order)
        await self.session.commit()
        await self._invalidate(order)
        return order

    async def refund_payment(self, payment_id: UUID) -> Payment:
        """Return money that arrived for a cancelled or already paid order."""
        provider = get_provider(get_settings())
        payment = await self._payment(Payment.id == payment_id)
        if payment.status != PaymentStatus.REFUND_REQUIRED:
            raise OrderStateError("This payment does not need a refund")
        await provider.refund(payment.reference, payment.amount)
        payment.status = PaymentStatus.REFUNDED
        await self.session.commit()
        return payment
