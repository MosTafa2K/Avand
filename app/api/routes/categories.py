from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DBSession, RequiredAdmin
from app.models.category import Category
from app.schemas.category import CategoryCreate, CategoryRead

router = APIRouter()


@router.get("", response_model=list[CategoryRead])
async def list_categories(db: DBSession):
    categories = await db.scalars(select(Category).order_by(Category.name))
    return categories.all()


@router.post("", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
async def create_category(data: CategoryCreate, db: DBSession, _: RequiredAdmin):
    category = Category(name=data.name, slug=data.slug)
    db.add(category)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Category name or slug already exists") from exc
    await db.refresh(category)
    return category
