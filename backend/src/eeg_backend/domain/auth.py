import re

from pydantic import BaseModel, ConfigDict, Field


def validate_new_username(username: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,20}", username):
        raise ValueError("账号须为 4–20 位英文字母、数字、下划线或短横线")
    if username.isdigit():
        raise ValueError("账号不能为纯数字")
    if username.lower() in {"admin", "root", "test"}:
        raise ValueError("该账号名称为保留名称")


def validate_new_password(password: str, username: str | None = None) -> None:
    if not (
        8 <= len(password) <= 32
        and re.fullmatch(r"[A-Za-z0-9]+", password)
        and re.search(r"[A-Za-z]", password)
        and re.search(r"[0-9]", password)
    ):
        raise ValueError("密码须为 8–32 位英文字母和数字，且同时包含字母与数字")
    if username is not None and password == username:
        raise ValueError("密码不能与账号相同")


class LoginInput(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    password: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$", repr=False)


class DebugModeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = Field(strict=True)


class PublicUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: str
    must_change_password: bool


class SessionUser(PublicUser):
    advanced_access: bool = False
