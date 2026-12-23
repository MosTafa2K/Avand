import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

import jwt
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import TokenType, create_token, decode_token, token_lifetime
from app.models.token import RefreshToken
from app.models.user import User
from app.schemas.auth import TokenResponse

logger = logging.getLogger(__name__)


class InvalidTokenError(Exception):
    pass


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings

    def _issue(self, user: User, family_id: UUID) -> TokenResponse:
        jti = uuid4()
        self.session.add(
            RefreshToken(
                id=jti,
                user_id=user.id,
                family_id=family_id,
                expires_at=datetime.now(UTC) + token_lifetime(TokenType.REFRESH, self.settings),
            )
        )
        subject = str(user.id)
        return TokenResponse(
            access_token=create_token(
                subject, TokenType.ACCESS, self.settings, version=user.token_version
            ),
            refresh_token=create_token(
                subject, TokenType.REFRESH, self.settings, version=user.token_version, jti=jti
            ),
        )

    async def login(self, user: User) -> TokenResponse:
        tokens = self._issue(user, uuid4())
        await self.session.commit()
        return tokens

    def _claims(self, token: str) -> tuple[UUID, UUID, int]:
        try:
            payload = decode_token(token, self.settings)
            if payload["type"] != TokenType.REFRESH.value:
                raise InvalidTokenError
            return UUID(payload["sub"]), UUID(payload["jti"]), int(payload["ver"])
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise InvalidTokenError from exc

    async def rotate(self, token: str) -> TokenResponse:
        """Exchange a refresh token for a new pair. Each token works only once."""
        user_id, jti, version = self._claims(token)
        now = datetime.now(UTC)
        family_id = await self.session.scalar(
            update(RefreshToken)
            .where(
                RefreshToken.id == jti,
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
            .values(revoked_at=now)
            .returning(RefreshToken.family_id)
        )
        if family_id is None:
            # A used token showing up again means it may have been stolen.
            row = await self.session.get(RefreshToken, jti)
            if row is not None and row.revoked_at is not None:
                logger.warning("refresh token reuse detected for user %s", row.user_id)
                await self._revoke(RefreshToken.family_id == row.family_id)
                await self.session.commit()
            raise InvalidTokenError
        user = await self.session.get(User, user_id)
        if user is None or not user.is_active or user.token_version != version:
            await self.session.commit()
            raise InvalidTokenError
        tokens = self._issue(user, family_id)
        await self.session.commit()
        return tokens

    async def logout(self, token: str) -> None:
        _, jti, _ = self._claims(token)
        family_id = await self.session.scalar(
            select(RefreshToken.family_id).where(RefreshToken.id == jti)
        )
        if family_id is not None:
            await self._revoke(RefreshToken.family_id == family_id)
            await self.session.commit()

    async def revoke_all(self, user: User) -> None:
        """Invalidate every access and refresh token of a user. The caller commits."""
        await self.session.execute(
            update(User).where(User.id == user.id).values(token_version=User.token_version + 1)
        )
        await self._revoke(RefreshToken.user_id == user.id)

    async def _revoke(self, condition) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(condition, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )

    async def delete_expired(self) -> int:
        result = await self.session.execute(
            delete(RefreshToken).where(RefreshToken.expires_at < datetime.now(UTC))
        )
        await self.session.commit()
        return result.rowcount
