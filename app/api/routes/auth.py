from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DBSession
from app.core import ratelimit
from app.core.config import Settings, get_settings
from app.core.security import TokenType, create_token, verify_password
from app.db import get_db
from app.repositories.users import UserRepository
from app.schemas.auth import ChangePasswordRequest, LoginRequest, RefreshRequest, TokenResponse
from app.schemas.user import UserCreate, UserRead
from app.services.auth import AuthService, InvalidTokenError
from app.services.users import ConflictError, InvalidCurrentPasswordError, UserService

router = APIRouter()
AppSettings = Annotated[Settings, Depends(get_settings)]


def _client_ip(request: Request) -> str:
    # Behind a proxy, run uvicorn with --proxy-headers so this is the real client.
    return request.client.host if request.client else "unknown"


async def _authenticate(
    request: Request, db: DBSession, email: str, password: str, settings: Settings
) -> TokenResponse:
    ip, account = _client_ip(request), email.strip().lower()
    window = settings.login_window_seconds
    pair_key = ratelimit.rate_key("login", ip, account)
    ip_key = ratelimit.rate_key("login-ip", ip)
    account_key = ratelimit.rate_key("login-account", account)
    # Count before checking the password so parallel guesses cannot slip through.
    await ratelimit.hit(pair_key, settings.login_max_attempts, window)
    await ratelimit.hit(ip_key, settings.login_max_attempts_per_ip, window)
    await ratelimit.hit(account_key, settings.login_max_attempts_per_account, window)

    user = await UserRepository(db).get_by_email(account)
    valid = await verify_password_async(password, user.hashed_password if user else None)
    if not valid or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        )
    await ratelimit.reset(pair_key)
    await ratelimit.refund(ip_key)
    await ratelimit.refund(account_key)
    return await AuthService(db, settings).login(user)


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(data: UserCreate, request: Request, db: DBSession, settings: AppSettings):
    await ratelimit.hit(
        ratelimit.rate_key("register", _client_ip(request)),
        settings.register_max_per_ip,
        settings.register_window_seconds,
    )
    try:
        return await UserService(db).create(data)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/change-password", status_code=status.HTTP_200_OK)
async def change_password(
    data: ChangePasswordRequest, db: DBSession, user: CurrentUser, settings: AppSettings
):
    key = ratelimit.rate_key("change-password", str(user.id))
    await ratelimit.hit(key, settings.login_max_attempts, settings.login_window_seconds)
    try:
        await UserService(db).change_password(user, data.current_password, data.new_password)
        return {"detail": "Password has changed successfully"}
    except InvalidCurrentPasswordError as exc:
        raise HTTPException(status_code=400, detail="Current password is incorrect") from exc
    await ratelimit.reset(key)
    return {"detail": "Password has changed successfully"}


@router.post("/login", response_model=TokenResponse)
async def login(data: LoginRequest, request: Request, db: DBSession, settings: AppSettings):
    return await _authenticate(request, db, data.email, data.password, settings)


@router.post("/token", response_model=TokenResponse, include_in_schema=False)
async def oauth_login(
    request: Request,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DBSession,
    settings: AppSettings,
):
    return await _authenticate(request, db, form.username, form.password, settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(data: RefreshRequest, db: DBSession, settings: AppSettings):
    try:
        return await AuthService(db, settings).rotate(data.refresh_token)
    except InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid refresh token") from exc


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(data: RefreshRequest, db: DBSession, settings: AppSettings):
    try:
        await AuthService(db, settings).logout(data.refresh_token)
    except InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid refresh token") from exc


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(user: CurrentUser, db: DBSession, settings: AppSettings):
    await AuthService(db, settings).revoke_all(user)
    await db.commit()
