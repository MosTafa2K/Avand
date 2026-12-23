from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DBSession
from app.schemas.booth import BoothCreate, BoothRead, BoothUpdate
from app.schemas.common import Page
from app.schemas.product import ProductRead
from app.services.booths import BoothService, ConflictError
from app.services.products import ProductService

router = APIRouter()


@router.get("", response_model=Page[BoothRead])
async def list_booths(
    db: DBSession,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
):
    # Deactivated booths are only visible to their owner, through /booths/me.
    items, total = await BoothService(db).list_booth(page, size, True)
    return Page(items=items, total=total, page=page, size=size)


@router.get("/me", response_model=Page[BoothRead])
async def list_mine_booths(
    db: DBSession,
    user: CurrentUser,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
):
    items, total = await BoothService(db).list_mine(user.id, page, size)
    return Page(items=items, total=total, page=page, size=size)


@router.post("", response_model=BoothRead)
async def create_booth(data: BoothCreate, db: DBSession, user: CurrentUser):
    try:
        return await BoothService(db).create(user_id=user.id, data=data)
    except ConflictError as ex:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(ex)) from ex


@router.get("/{booth_id}", response_model=BoothRead)
async def get_booth(
    booth_id: UUID,
    db: DBSession,
):
    booth = await BoothService(db).get(booth_id)
    if booth is None or not booth.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booth not found")
    return booth


@router.get("/{booth_id}/products", response_model=Page[ProductRead])
async def list_booth_products(
    booth_id: UUID,
    db: DBSession,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
):
    booth = await BoothService(db).get(booth_id)
    if booth is None or not booth.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booth not found",
        )

    items, total = await ProductService(db).products_list(
        page=page,
        size=size,
        booth_id=booth_id,
    )
    return Page(items=items, total=total, page=page, size=size)


@router.patch("/{booth_id}", response_model=BoothRead)
async def update_booth(
    booth_id: UUID,
    data: BoothUpdate,
    db: DBSession,
    user: CurrentUser,
):
    try:
        booth = await BoothService(db).update(booth_id, user.id, data)
    except ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    if booth is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booth not found",
        )

    return booth


@router.delete("/{booth_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_booth(db: DBSession, user: CurrentUser, booth_id: UUID):
    try:
        deleted = await BoothService(db).delete(booth_id=booth_id, user_id=user.id)
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booth not found")
