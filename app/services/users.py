from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password_async, verify_password_async
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.user import UserCreate, UserUpdate
from app.services.auth import AuthService


class ConflictError(Exception):
    pass


class InvalidCurrentPasswordError(Exception):
    pass


class UserService:
    def __init__(self, session: AsyncSession):
        self.repository = UserRepository(session)

    async def create(self, data: UserCreate) -> User:
        if await self.repository.get_by_email(str(data.email)):
            raise ConflictError("A user with this email already exists")
        user = User(
            email=str(data.email).lower(),
            full_name=data.full_name,
            hashed_password=await hash_password_async(data.password),
        )
        try:
            return await self.repository.add(user)
        except IntegrityError as exc:  # concurrent registration with the same email
            raise ConflictError("A user with this email already exists") from exc

    async def get(self, user_id: UUID) -> User | None:
        return await self.repository.get(user_id)

    async def update(self, user: User, data: UserUpdate) -> User:
        if data.full_name is not None:
            user.full_name = data.full_name
        await self.repository.session.commit()
        await self.repository.session.refresh(user)
        return user

    async def change_password(
        self, user: User, current_password: str, new_password: str
    ) -> None:
        if not await verify_password_async(current_password, user.hashed_password):
            raise InvalidCurrentPasswordError
        user.hashed_password = await hash_password_async(new_password)
        await AuthService(self.repository.session, get_settings()).revoke_all(user)
        await self.repository.session.commit()

    async def list(self, page: int, size: int, search: str | None = None) -> tuple[list[User], int]:
        return await self.repository.list(page, size, search)
