from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.analytics import AnalyticsRepository


def _bounds(start_date: date | None, end_date: date | None):
    """end_date is inclusive, so the upper bound is midnight of the next day."""
    started = datetime.combine(start_date, time.min, UTC) if start_date else None
    ended = datetime.combine(end_date + timedelta(days=1), time.min, UTC) if end_date else None
    return started, ended


class AnalyticsService:
    def __init__(self, session: AsyncSession):
        self.repository = AnalyticsRepository(session)

    async def get_booth_sales(
        self, booth_id: UUID, start_date: date | None = None, end_date: date | None = None
    ):
        started, ended = _bounds(start_date, end_date)
        return await self.repository.get_booth_sales(booth_id, started, ended)

    async def get_platform_sales(
        self, start_date: date | None = None, end_date: date | None = None
    ) -> dict:
        started, ended = _bounds(start_date, end_date)
        return await self.repository.get_platform_sales(start_date=started, end_date=ended)

    async def get_top_products(
        self,
        limit: int = 10,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[dict]:
        started, ended = _bounds(start_date, end_date)
        return await self.repository.get_top_products(limit, started, ended)

    async def get_sales_by_category(
        self, start_date: date | None = None, end_date: date | None = None
    ) -> list[dict]:
        started, ended = _bounds(start_date, end_date)
        return await self.repository.get_sales_by_category(started, ended)
