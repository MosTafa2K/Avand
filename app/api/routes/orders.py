from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DBSession
from app.schemas.common import Page
from app.schemas.order import OrderCreate, OrderRead
from app.services.orders import InsufficientStockError, OrderService, ProductUnavailableError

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
async def create_order(data: OrderCreate, db: DBSession, user: CurrentUser):
    try:
        return await OrderService(db).create_order(user.id, data)
    except ProductUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InsufficientStockError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
