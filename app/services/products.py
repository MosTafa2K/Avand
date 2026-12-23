from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import invalidate_catalog_changes
from app.models.booth import Booth
from app.models.category import Category
from app.models.order import OrderItem
from app.models.product import Product
from app.repositories.booths import BoothRepository
from app.repositories.products import ProductRepository
from app.repositories.vendors import VendorRepository
from app.schemas.product import ProductCreate, ProductUpdate
from app.services.booths import ConflictError


class ProductService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.vendors = VendorRepository(session)
        self.booths = BoothRepository(session)
        self.products = ProductRepository(session)

    async def _check_ownership(self, booth_id: UUID, user_id: UUID) -> bool:
        booth = await self.booths.get(booth_id=booth_id)
        if booth is None:
            return False
        vendor = await self.vendors.get_by_user_id(user_id=user_id)

        return vendor is not None and booth.vendor_id == vendor.id

    async def create(self, user_id: UUID, booth_id: UUID, data: ProductCreate):
        if not await self._check_ownership(booth_id, user_id):
            raise PermissionError("Booth not found or You do not own it")
        if await self.products.get_by_booth_and_name(booth_id, data.name):
            raise ConflictError("A product with this name is already exists in this booth")
        if (
            data.category_id is not None
            and await self.session.get(Category, data.category_id) is None
        ):
            raise ValueError("Category not found")
        product = Product(
            booth_id=booth_id,
            category_id=data.category_id,
            name=data.name,
            description=data.description,
            stock=data.stock,
            price=data.price,
        )
        try:
            self.session.add(product)
            await self.session.commit()
            await self.session.refresh(product)
            return product
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("A product with this name is already exists in this booth") from exc

    async def get(self, product_id: UUID):
        product = await self.products.get(product_id)
        if product is None or not product.is_active:
            return None
        booth = await self.session.get(Booth, product.booth_id)
        return product if booth and booth.is_active else None

    async def _lock(self, product_id: UUID) -> Product | None:
        return await self.session.scalar(
            select(Product)
            .where(Product.id == product_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def adjust_stock(self, product_id: UUID, user_id: UUID, delta: int):
        """Add to or remove from stock without overwriting concurrent orders."""
        product = await self._lock(product_id)
        if product is None:
            return None
        if not await self._check_ownership(product.booth_id, user_id):
            raise PermissionError("Booth not found or You do not own it")
        if product.stock + delta < 0:
            raise ConflictError("Stock cannot become negative")
        product.stock += delta
        await self.session.commit()
        return await self.products.get(product_id)

    async def products_list(
        self,
        page: int,
        size: int,
        booth_id: UUID | None = None,
        active_only: bool = True,
        search: str | None = None,
        min_rating: float | None = None,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        city: str | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ):
        return await self.products.list_(
            page=page,
            size=size,
            booth_id=booth_id,
            active_only=active_only,
            search=search,
            min_rating=min_rating,
            min_price=min_price,
            max_price=max_price,
            city=city,
            sort_by=sort_by,
            sort_order=sort_order,
        )

    async def list_mine(self, page: int, size: int, booth_id: UUID, user_id: UUID):
        if not await self._check_ownership(booth_id, user_id):
            raise PermissionError("Booth not found or You do not own it")
        return await self.products.list_(
            page=page,
            size=size,
            booth_id=booth_id,
            active_only=False,
        )

    async def update(self, product_id: UUID, user_id: UUID, data: ProductUpdate):
        product = await self.products.get(product_id)
        if product is None:
            return None
        if not await self._check_ownership(product.booth_id, user_id):
            raise PermissionError("Booth not found You do not own it")
        updates_data = data.model_dump(exclude_unset=True, exclude_none=True)
        if (
            "category_id" in updates_data
            and await self.session.get(Category, updates_data["category_id"]) is None
        ):
            raise ValueError("Category not found")
        if "name" in updates_data and updates_data["name"] != product.name:
            if await self.products.get_by_booth_and_name(product.booth_id, updates_data["name"]):
                raise ConflictError("A product with this name is already exists in this booth")
        for field, value in updates_data.items():
            setattr(product, field, value)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConflictError("A product with this name is already exists in this booth") from exc
        if "name" in updates_data or "category_id" in updates_data:
            await invalidate_catalog_changes()
        return await self.products.get(product.id)

    async def delete(self, product_id: UUID, user_id: UUID):
        product = await self.products.get(product_id)
        if product is None:
            return None
        if not await self._check_ownership(product.booth_id, user_id):
            raise PermissionError("Booth not found You do not own it")
        # Products that appear in orders are deactivated, not deleted.
        has_orders = await self.session.scalar(
            select(OrderItem.id).where(OrderItem.product_id == product.id).limit(1)
        )
        if has_orders:
            product.is_active = False
        else:
            await self.session.delete(product)
        await self.session.commit()
        return True
