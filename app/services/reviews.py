from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import SALE_STATUS, Order, OrderItem
from app.models.review import Review
from app.schemas.product import ReviewCreate
from app.services.booths import ConflictError


class NotPurchasedError(Exception):
    pass


class ReviewService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_(self, product_id: UUID, page: int, size: int):
        where = Review.product_id == product_id
        items = await self.session.scalars(
            select(Review)
            .where(where)
            .order_by(Review.created_at.desc(), Review.id)
            .offset((page - 1) * size)
            .limit(size)
        )
        total = await self.session.scalar(select(func.count()).select_from(Review).where(where))
        return list(items), int(total or 0)

    async def create(self, user_id: UUID, product_id: UUID, data: ReviewCreate) -> Review:
        bought = await self.session.scalar(
            select(OrderItem.id)
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                Order.user_id == user_id,
                Order.status == SALE_STATUS,
                OrderItem.product_id == product_id,
            )
            .limit(1)
        )
        if not bought:
            raise NotPurchasedError("Only buyers of this product can review it")
        review = Review(
            user_id=user_id, product_id=product_id, rating=data.rating, comment=data.comment
        )
        self.session.add(review)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("You have already reviewed this product") from exc
        return review
