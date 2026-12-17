import re

from pydantic import BaseModel, EmailStr, Field, field_validator

_USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$")


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    username: str | None = None

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) < 3 or len(cleaned) > 32:
            raise ValueError("Kullanıcı adı 3 ile 32 karakter arasında olmalıdır.")
        if not _USERNAME_RE.fullmatch(cleaned):
            raise ValueError(
                "Kullanıcı adı harf veya rakamla başlamalı; yalnızca İngilizce harf, "
                "rakam, '.', '_' ve '-' içerebilir."
            )
        return cleaned

    @field_validator("password")
    @classmethod
    def _validate_password_strength(cls, value: str) -> str:
        if not (any(ch.isalpha() for ch in value) and any(ch.isdigit() for ch in value)):
            raise ValueError(
                "Şifre en az 8 karakter olmalı ve en az bir harf ile bir rakam içermelidir."
            )
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    username: str | None = None


class MeOut(UserOut):
    cash: str  # para her zaman string: "10000.00000000"
    available_cash: str  # cash − açık LIMIT BUY emirlerinin ayırdığı nakit
