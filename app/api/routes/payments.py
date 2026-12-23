from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import func, select

from app.api.deps import DBSession, RequiredAdmin
from app.core.config import get_settings
from app.models.order import Payment, PaymentStatus
from app.schemas.common import Page
from app.schemas.order import PaymentRead, PaymentWebhook
from app.services.orders import (
    AmountMismatchError,
    OrderNotFoundError,
    OrderService,
    OrderStateError,
)
from app.services.payments import PaymentsDisabledError, valid_signature

router = APIRouter()


async def _apply(db, reference, status, amount):
    try:
        return await OrderService(db).apply_payment_result(reference, status, amount)
    except OrderNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AmountMismatchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/webhook", response_model=PaymentRead)
async def payment_webhook(
    request: Request, db: DBSession, x_signature: str = Header(default="")
):
    """Signed callback: X-Signature is HMAC-SHA256 of the raw body."""
    body = await request.body()
    secret = get_settings().payment_webhook_secret.get_secret_value()
    if len(body) > 10_000 or not valid_signature(body, x_signature, secret):
        raise HTTPException(status_code=401, detail="Invalid signature")
    try:
        data = PaymentWebhook.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Invalid payload") from exc
    return await _apply(db, data.reference, data.status, data.amount)


@router.post("/fake/{reference}/complete", response_model=PaymentRead)
async def complete_fake_payment(
    reference: str, db: DBSession, outcome: str = Query("succeeded", pattern="^(succeeded|failed)$")
):
    """Development only: pretend the customer paid."""
    settings = get_settings()
    if settings.payment_provider != "fake" or settings.is_production:
        raise HTTPException(status_code=404, detail="Not found")
    amount = await db.scalar(select(Payment.amount).where(Payment.reference == reference))
    if amount is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    return await _apply(db, reference, outcome, amount)


@router.get("", response_model=Page[PaymentRead])
async def list_payments(
    db: DBSession,
    _: RequiredAdmin,
    status: PaymentStatus | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
):
    where = [Payment.status == status] if status else []
    items = await db.scalars(
        select(Payment)
        .where(*where)
        .order_by(Payment.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    total = await db.scalar(select(func.count()).select_from(Payment).where(*where))
    return Page(items=list(items), total=total or 0, page=page, size=size)


@router.post("/{payment_id}/refund", response_model=PaymentRead)
async def refund_payment(payment_id: UUID, db: DBSession, _: RequiredAdmin):
    try:
        return await OrderService(db).refund_payment(payment_id)
    except OrderNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OrderStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PaymentsDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
