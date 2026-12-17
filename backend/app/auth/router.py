"""Kayıt, giriş, çıkış ve /me (K1 · Hafta 1 · görev 1.4)."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.service import available_cash
from app.auth.deps import current_user
from app.auth.schemas import Credentials, LoginRequest, MeOut, UserOut
from app.auth.security import COOKIE_NAME, hash_password, make_session_token, verify_password
from app.config import get_settings
from app.db import get_session
from app.errors import AppError
from app.models import Account, CashEntry, User
from app.money import fmt
from app.ratelimit import login_limiter, register_limiter

router = APIRouter(tags=["auth"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
# Argon2id varsayılan executor'ı (DNS/ağ çağrılarıyla paylaşılan) doldurmasın diye ayrı havuz.
_argon2_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="argon2")


def _normalize(email: str) -> str:
    return email.strip().lower()


def _is_username_conflict(exc: IntegrityError) -> bool:
    orig = exc.orig
    cause = getattr(orig, "__cause__", None)
    constraint = getattr(orig, "constraint_name", None) or getattr(cause, "constraint_name", None)
    if constraint:
        return constraint == "uq_users_username_lower"
    return "uq_users_username_lower" in str(orig)


@router.post("/auth/register", status_code=status.HTTP_201_CREATED, response_model=UserOut)
async def register(body: Credentials, session: SessionDep) -> UserOut:
    # Genel kayıt hız sınırı: aşılırsa Argon2 çalıştırmadan 429 döndürür.
    register_limiter.hit("global")
    settings = get_settings()
    email = _normalize(body.email)
    # Argon2id CPU-yoğun; event loop ve varsayılan havuzu bloklamamak için ayrı havuzda çalışır.
    password_hash = await asyncio.get_running_loop().run_in_executor(
        _argon2_executor, hash_password, body.password
    )
    try:
        # Kullanıcı + hesap + başlangıç bakiyesi TEK transaction: ya hepsi ya hiçbiri.
        async with session.begin():
            user = User(email=email, username=body.username, password_hash=password_hash)
            session.add(user)
            await session.flush()
            account = Account(user_id=user.id, cash=settings.starting_cash)
            session.add(account)
            await session.flush()
            session.add(CashEntry(account_id=account.id, amount=settings.starting_cash,
                                  kind="INITIAL"))
    except IntegrityError as exc:
        if _is_username_conflict(exc):
            raise AppError(409, "USERNAME_TAKEN", "Bu kullanıcı adı zaten kullanımda.") from exc
        raise AppError(409, "EMAIL_TAKEN", "Bu e-posta ile kayıtlı bir hesap var.") from exc
    return UserOut(id=str(user.id), email=user.email, username=user.username)


@router.post("/auth/login", response_model=UserOut)
async def login(body: LoginRequest, session: SessionDep, response: Response) -> UserOut:
    settings = get_settings()
    # Kaba kuvvet denemelerine karşı: e-posta başına dakikada 5 deneme, aşılırsa 429.
    login_limiter.hit(_normalize(body.email))
    user = (
        await session.execute(select(User).where(User.email == _normalize(body.email)))
    ).scalar_one_or_none()
    user_id = user.id if user else None
    user_email = user.email if user else None
    user_username = user.username if user else None
    password_hash = user.password_hash if user else None
    # Argon2 beklenirken DB bağlantısı havuza iade edilsin; rollback sonrası ORM'e erişilmez.
    await session.rollback()
    verified = await asyncio.get_running_loop().run_in_executor(
        _argon2_executor, verify_password, password_hash, body.password
    )
    if not verified or user_id is None or user_email is None:
        raise AppError(401, "INVALID_CREDENTIALS", "E-posta veya şifre hatalı.")
    response.set_cookie(
        COOKIE_NAME,
        make_session_token(user_id),
        max_age=settings.session_max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return UserOut(id=str(user_id), email=user_email, username=user_username)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> Response:
    settings = get_settings()
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax",
                           secure=settings.cookie_secure)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=MeOut)
async def me(user: Annotated[User, Depends(current_user)], session: SessionDep) -> MeOut:
    account = (
        await session.execute(select(Account).where(Account.user_id == user.id))
    ).scalar_one()
    avail = await available_cash(session, account, get_settings().fee_rate)
    return MeOut(
        id=str(user.id),
        email=user.email,
        username=user.username,
        cash=fmt(account.cash),
        available_cash=fmt(avail),
    )
