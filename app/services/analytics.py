from datetime import UTC, date, datetime, time
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.analytics import AnalyticsRepository


class AnalyticsService:
    def __init__(self, session: AsyncSession):
        self.repository = AnalyticsRepository(session)

    async def get_booth_sales(
        self,
        booth_id: UUID,
        start_date: date | None = None,
        end_date: date | None = None,
    ):
        started_at = datetime.combine(start_date, time.min, UTC) if start_date is not None else None
        ended_at = datetime.combine(end_date, time.min, UTC) if end_date is not None else None
        return await self.repository.get_booth_sales(booth_id, started_at, ended_at)

    async def get_platform_sales(
        self,
        start_date=None,
        end_date=None,
    ) -> dict:
        result = await self.repository.get_platform_sales(
            start_date=start_date,
            end_date=end_date,
        )
        return result
