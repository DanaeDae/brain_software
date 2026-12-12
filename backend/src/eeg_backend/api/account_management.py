"""Administrator-only doctor account management."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from eeg_backend.api.auth import COOKIE_NAME, Database, require_user
from eeg_backend.application.auth import PASSWORD_HASH, requires_password_change, session_user
from eeg_backend.domain.auth import PublicUser, validate_new_username
from eeg_backend.infrastructure.persistence.database import is_sqlite_unique_violation
from eeg_backend.infrastructure.persistence.models import LoginSession, User

router = APIRouter(prefix="/api/admin/users", tags=["account-management"])


def require_admin(user: Annotated[PublicUser, Depends(require_user)]) -> PublicUser:
    if user.role != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user


Admin = Annotated[PublicUser, Depends(require_admin)]


def doctor(db, user_id):
    user = db.get(User, user_id)
    if not user or user.role != "doctor":
        raise HTTPException(404, "医师账号不存在")
    return user


def lock_and_revalidate(db, request, admin):
    # Release the dependency's read snapshot, then serialize authorization with writes.
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    current = session_user(db, request.cookies.get(COOKIE_NAME))
    if (
        not current
        or current.id != admin.id
        or current.role != "admin"
        or requires_password_change(current)
    ):
        db.rollback()
        raise HTTPException(403, "管理员会话已失效，请重新登录")


@router.get("")
def list_users(db: Database, _admin: Admin):
    return [
        {"id": u.id, "username": u.username, "active": u.is_active, "role": u.role}
        for u in db.scalars(
            select(User)
            .where(User.role.in_(["admin", "doctor"]))
            .order_by((User.role != "admin"), User.id)
        )
    ]


class CreateAccountInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str


@router.post("", status_code=201)
def create(values: CreateAccountInput, request: Request, db: Database, admin: Admin):
    try:
        validate_new_username(values.username)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    hashed = PASSWORD_HASH.hash(values.username)
    lock_and_revalidate(db, request, admin)
    user = User(
        username=values.username,
        password_hash=hashed,
        role="doctor",
        must_change_password=True,
    )
    db.add(user)
    try:
        db.flush()
        db.commit()
        request.state.audit_object = str(user.id)
    except IntegrityError as error:
        db.rollback()
        if is_sqlite_unique_violation(error):
            raise HTTPException(409, "账号已存在") from None
        raise
    return {"id": user.id, "username": user.username, "active": user.is_active}


class ActiveInput(BaseModel):
    active: bool


@router.post("/{user_id}/reset-password", status_code=204)
def reset_password(
    user_id: int,
    request: Request,
    db: Database,
    admin: Admin,
    values: dict[str, object] | None = None,
):
    if values:
        raise HTTPException(422, "重置密码无需提交参数")
    username = doctor(db, user_id).username
    hashed = PASSWORD_HASH.hash(username)
    lock_and_revalidate(db, request, admin)
    user = doctor(db, user_id)
    user.password_hash = hashed
    user.must_change_password = True
    user.failed_attempts = 0
    user.locked_until = 0
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    db.commit()


@router.put("/{user_id}/active", status_code=204)
def set_active(user_id: int, values: ActiveInput, request: Request, db: Database, admin: Admin):
    lock_and_revalidate(db, request, admin)
    user = doctor(db, user_id)
    request.state.audit_reason = "enabled" if values.active else "disabled"
    user.is_active = values.active
    if not values.active:
        db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    db.commit()
