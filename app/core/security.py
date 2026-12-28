from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings

password_hash = PasswordHash.recommended()
# Verified when the account does not exist, so response time does not reveal it.
_DUMMY_HASH = password_hash.hash("dummy-password-for-timing")


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


async def hash_password_async(password: str) -> str:
    """Argon2 is CPU-heavy; run it off the event loop."""
    return await run_in_threadpool(hash_password, password)


async def verify_password_async(password: str, hashed: str | None) -> bool:
    ok = await run_in_threadpool(verify_password, password, hashed or _DUMMY_HASH)
    return ok and hashed is not None


def token_lifetime(token_type: TokenType, settings: Settings) -> timedelta:
    if token_type == TokenType.ACCESS:
        return timedelta(minutes=settings.access_token_expire_minutes)
    return timedelta(days=settings.refresh_token_expire_days)


def create_token(
    subject: str,
    token_type: TokenType,
    settings: Settings,
    *,
    version: int = 0,
    jti: UUID | None = None,
) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": subject,
            "type": token_type.value,
            "ver": version,
            "jti": str(jti or uuid4()),
            "iat": now,
            "exp": now + token_lifetime(token_type, settings),
        },
        settings.secret_key.get_secret_value(),
        algorithm="HS256",
    )


def decode_token(token: str, settings: Settings) -> dict:
    return jwt.decode(
        token,
        settings.secret_key.get_secret_value(),
        algorithms=["HS256"],
        options={"require": ["sub", "type", "ver", "jti", "exp"]},
    )
