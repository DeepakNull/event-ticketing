import asyncio

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.rate_limit import rate_limit
from app.core.security import (
    create_access_token, hash_password, verify_against_dummy, verify_password,
)
from app.db.session import get_db
from app.models import User
from app.schemas.auth import LoginIn, RegisterIn, TokenOut, UserOut

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post(
    "/register", response_model=UserOut, status_code=201,
    dependencies=[Depends(rate_limit("register", 5))],
)
async def register(body: RegisterIn, db: AsyncSession = Depends(get_db)):
    if await db.scalar(select(User).where(User.email == body.email)):
        raise AppError(409, "EMAIL_TAKEN", "Email already registered")
    # hashing is CPU-heavy: run it in a thread so the event loop isn't blocked
    pw_hash = await asyncio.to_thread(hash_password, body.password)
    user = User(email=body.email, password_hash=pw_hash, name=body.name, role=body.role)
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:  # two simultaneous registrations: the DB constraint wins
        await db.rollback()
        raise AppError(409, "EMAIL_TAKEN", "Email already registered")
    await db.refresh(user)  # loads created_at, which the database filled in
    return user


@router.post(
    "/login", response_model=TokenOut,
    dependencies=[Depends(rate_limit("login", 10))],
)
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.email == body.email))
    if user is None:
        await asyncio.to_thread(verify_against_dummy, body.password)
        raise AppError(401, "INVALID_CREDENTIALS", "Invalid email or password")
    if not await asyncio.to_thread(verify_password, body.password, user.password_hash):
        raise AppError(401, "INVALID_CREDENTIALS", "Invalid email or password")
    return TokenOut(access_token=create_access_token(user.id), user=UserOut.model_validate(user))