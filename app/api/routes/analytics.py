from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, RequiredAdmin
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


@router.get(
    "/booths/{booth_id}/analytics/sales",
    response_model=BoothSalesAnalytics,
)
async def get_booth_sales(
    booth_id: UUID,
    current_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)

    booth_exists = await db.execute(select(Booth.id).where(Booth.id == booth_id))
    if booth_exists.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booth not found.",
        )

    ownership = await db.execute(
        select(Booth.id)
        .join(Booth.vendor)
        .where(Booth.id == booth_id, Vendor.user_id == current_user.id)
    )
    if ownership.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to access this booth.",
        )

    return await AnalyticsService(db).get_booth_sales(
        booth_id=booth_id,
        start_date=start_date,
        end_date=end_date,
    )


@router.get(
    "/analytics/platform",
    response_model=PlatformSalesAnalytics,
)
async def get_platform_analytics(
    admin: RequiredAdmin,
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)

    return await AnalyticsService(db).get_platform_sales(
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/analytics/top-products", response_model=list[TopProduct])
async def get_top_products(
    _: RequiredAdmin,
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)
    return await AnalyticsService(db).get_top_products(
        limit=limit, start_date=start_date, end_date=end_date
    )


@router.get("/analytics/sales-by-category", response_model=list[CategorySales])
async def get_sales_by_category(
    _: RequiredAdmin,
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
):
    _validate_range(start_date, end_date)
    return await AnalyticsService(db).get_sales_by_category(
        start_date=start_date, end_date=end_date
    )
