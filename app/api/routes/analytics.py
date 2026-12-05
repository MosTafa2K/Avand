from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, RequiredAdmin
from app.core.cache import (
    analytics_key,
    cache_snapshot,
    cached_response,
    flush_analytics_cache,
    reset_cache_stats,
)
from app.db import get_db
from app.models.booth import Booth
from app.models.vendor import Vendor
from app.schemas.analytics import (
    BoothSalesAnalytics,
    CategorySales,
    PlatformSalesAnalytics,
    TopProduct,
)
from app.services.analytics import AnalyticsService

router = APIRouter()

BOOTH_ADAPTER = TypeAdapter(BoothSalesAnalytics)
PLATFORM_ADAPTER = TypeAdapter(PlatformSalesAnalytics)
TOP_ADAPTER = TypeAdapter(list[TopProduct])
CATEGORY_ADAPTER = TypeAdapter(list[CategorySales])


def _validate_range(start_date: date | None, end_date: date | None) -> None:
    if (start_date is None) != (end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both start_date and end_date must be provided together.",
        )
    # end_date is inclusive, so start_date == end_date (a single day) is valid.
    if start_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must not be after end_date.",
        )


@router.get("/booths/{booth_id}/analytics/sales", response_model=BoothSalesAnalytics)
async def get_booth_sales(
    booth_id: UUID,
    current_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)

    owner_id = await db.scalar(
        select(Vendor.user_id).join(Booth, Booth.vendor_id == Vendor.id).where(Booth.id == booth_id)
    )
    if owner_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booth not found.")
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to access this booth.",
        )

    service = AnalyticsService(db)
    return await cached_response(
        key=analytics_key("booth", booth_id, start_date, end_date),
        loader=lambda: service.get_booth_sales(
            booth_id=booth_id, start_date=start_date, end_date=end_date
        ),
        adapter=BOOTH_ADAPTER,
    )


@router.get("/analytics/platform", response_model=PlatformSalesAnalytics)
async def get_platform_analytics(
    admin: RequiredAdmin,
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)
    service = AnalyticsService(db)
    return await cached_response(
        key=analytics_key("platform", start_date, end_date),
        loader=lambda: service.get_platform_sales(start_date=start_date, end_date=end_date),
        adapter=PLATFORM_ADAPTER,
    )


@router.get("/analytics/top-products", response_model=list[TopProduct])
async def get_top_products(
    admin: RequiredAdmin,
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)
    service = AnalyticsService(db)
    return await cached_response(
        key=analytics_key("top", limit, start_date, end_date),
        loader=lambda: service.get_top_products(
            limit=limit, start_date=start_date, end_date=end_date
        ),
        adapter=TOP_ADAPTER,
    )


@router.get("/analytics/sales-by-category", response_model=list[CategorySales])
async def get_sales_by_category(
    admin: RequiredAdmin,
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)
    service = AnalyticsService(db)
    return await cached_response(
        key=analytics_key("category", start_date, end_date),
        loader=lambda: service.get_sales_by_category(start_date=start_date, end_date=end_date),
        adapter=CATEGORY_ADAPTER,
    )


@router.get("/analytics/cache-stats")
async def get_cache_stats(admin: RequiredAdmin):
    return cache_snapshot()


@router.post("/analytics/cache/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_cache(admin: RequiredAdmin):
    """Clear all analytics keys and zero the hit/miss counters (used between load tests)."""
    await flush_analytics_cache()
    reset_cache_stats()
