from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, status

from app.api.deps import CurrentUser, DBSession, RequiredAdmin
from app.schemas.common import Page
from app.schemas.order import OrderCreate, OrderRead, PaymentRead, RefundRequest
from app.services.orders import (
    InsufficientStockError,
    OrderNotFoundError,
    OrderService,
    OrderStateError,
    ProductUnavailableError,
)
from app.services.payments import PaymentsDisabledError

router = APIRouter()

_ERRORS = {
    ProductUnavailableError: 404,
    OrderNotFoundError: 404,
    InsufficientStockError: 409,
    OrderStateError: 409,
    PaymentsDisabledError: 503,
}


async def _run(operation):
    try:
        return await operation
    except tuple(_ERRORS) as exc:
        raise HTTPException(status_code=_ERRORS[type(exc)], detail=str(exc)) from exc


@router.get("", response_model=Page[OrderRead])
async def list_orders(
    db: DBSession,
    user: CurrentUser,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    product_search: str | None = Query(
        None, max_length=100, description="Find orders containing a product by name"
    ),
):
    items, total = await OrderService(db).list_for_user(
        user_id=user.id,
        page=page,
        size=size,
        product_search=product_search,
    )
    return Page(items=items, total=total, page=page, size=size)


@router.post("", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
async def create_order(
    data: OrderCreate,
    db: DBSession,
    user: CurrentUser,
    idempotency_key: str | None = Header(default=None, min_length=8, max_length=100),
):
    return await _run(OrderService(db).create_order(user.id, data, idempotency_key))


@router.get("/{order_id}", response_model=OrderRead)
async def get_order(order_id: UUID, db: DBSession, user: CurrentUser):
    return await _run(OrderService(db).get(order_id, user.id))


@router.post("/{order_id}/pay", response_model=PaymentRead)
async def pay_order(order_id: UUID, db: DBSession, user: CurrentUser):
    return await _run(OrderService(db).start_payment(order_id, user.id))


@router.post("/{order_id}/cancel", response_model=OrderRead)
async def cancel_order(order_id: UUID, db: DBSession, user: CurrentUser):
    return await _run(OrderService(db).cancel(order_id, user.id))


@router.post("/{order_id}/refund", response_model=OrderRead)
async def refund_order(order_id: UUID, data: RefundRequest, db: DBSession, _: RequiredAdmin):
    return await _run(OrderService(db).refund_order(order_id, data.restock))
