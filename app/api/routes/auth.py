from typing import Annotated
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.config import Settings, get_settings
from app.core.security import TokenType, create_token, verify_password
from app.db import get_db
from app.repositories.users import UserRepository
from app.schemas.auth import ChangePasswordRequest, LoginRequest, RefreshRequest, TokenResponse
from app.schemas.user import UserCreate, UserRead
from app.services.users import ConflictError, InvalidCurrentPasswordError, UserService

router = APIRouter()


def _tokens(user_id: UUID, settings: Settings):
    return TokenResponse(
        access_token=create_token(str(user_id), TokenType.ACCESS, settings),
        refresh_token=create_token(str(user_id), TokenType.REFRESH, settings),
    )


async def _authenticate(db, email: str, password: str, settings: Settings):
    user = await UserRepository(db).get_by_email(str(email))
    if user is None or not user.is_active or not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        )
    return _tokens(user.id, settings)


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(data: UserCreate, db: Annotated[AsyncSession, Depends(get_db)]):
    try:
        return await UserService(db).create(data)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/change-password", status_code=status.HTTP_200_OK)
async def change_password(
    data: ChangePasswordRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: CurrentUser,
) -> None:
    try:
        await UserService(db).change_password(user, data.current_password, data.new_password)
        return {"detail": "Password has changed successfully"}
    except InvalidCurrentPasswordError as exc:
        raise HTTPException(status_code=400, detail="Current password is incorrect") from exc


@router.post("/login", response_model=TokenResponse)
async def login(
    data: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    return await _authenticate(db, data.email, data.password, settings)


@router.post("/token", response_model=TokenResponse, include_in_schema=False)
async def oauth_login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    return await _authenticate(db, form.username, form.password, settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    data: RefreshRequest,
    settings: Annotated[Settings, Depends(get_settings)],
):
    try:
        payload = jwt.decode(
            data.refresh_token, settings.secret_key.get_secret_value(), algorithms=["HS256"]
        )
        if payload.get("type") != TokenType.REFRESH.value:
            raise ValueError("wrong token type")
        subject = payload["sub"]
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid refresh token") from exc
    return _tokens(subject, settings)
