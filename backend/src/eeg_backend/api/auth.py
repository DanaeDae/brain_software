import time
from collections.abc import Generator
from contextlib import nullcontext
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy import delete, exists, or_, select, text, update
from sqlalchemy.orm import Session

from eeg_backend.application.audit import audit_event, audit_source
from eeg_backend.application.auth import (
    PASSWORD_HASH,
    AccountLocked,
    InvalidCredentials,
    authenticate,
    is_builtin_admin,
    requires_password_change,
    revoke_session,
    session_identity,
    session_user,
    token_digest,
)
from eeg_backend.domain.acquisition import ACTIVE_STATES
from eeg_backend.domain.auth import (
    DebugModeInput,
    LoginInput,
    PublicUser,
    SessionUser,
    validate_new_password,
)
from eeg_backend.infrastructure.persistence.models import AcquisitionSession, LoginSession, User

COOKIE_NAME = "eeg_session"


class AuthRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def handle_auth(request: Request):
            try:
                return await handle(request)
            except RequestValidationError:
                # Auth request bodies can contain passwords.
                raise HTTPException(422, "请求格式错误，请检查输入后重试") from None

        return handle_auth


router = APIRouter(prefix="/api/auth", tags=["auth"], route_class=AuthRoute)


def database_session(request: Request) -> Generator[Session]:
    with Session(request.app.state.engine) as db:
        yield db


Database = Annotated[Session, Depends(database_session)]


def public_user(user: User) -> PublicUser:
    result = PublicUser.model_validate(user)
    result.must_change_password = requires_password_change(user)
    return result


def public_session(user: User, advanced_access: bool) -> SessionUser:
    profile = public_user(user)
    return SessionUser(
        **profile.model_dump(),
        advanced_access=(
            advanced_access and is_builtin_admin(user) and not profile.must_change_password
        ),
    )


def require_user(request: Request, db: Database) -> PublicUser:
    user = session_user(db, request.cookies.get(COOKIE_NAME))
    if user is None:
        raise HTTPException(401, "请先登录或重新登录")
    request.state.audit_actor = ("account", user.username)
    if requires_password_change(user):
        raise HTTPException(403, "请先修改密码")
    return public_user(user)


@router.post("/login", response_model=SessionUser)
def login(credentials: LoginInput, request: Request, response: Response, db: Database):
    settings = request.app.state.settings
    request.state.audit_object = credentials.username
    try:
        user, token = authenticate(
            db, credentials, request.cookies.get(COOKIE_NAME), settings.session_ttl_seconds,
        )
    except AccountLocked:
        request.state.audit_reason = "account_locked"
        raise HTTPException(429, "尝试次数过多，请在 5 分钟后重试") from None
    except InvalidCredentials as error:
        if error.newly_locked:
            audit_event(
                getattr(request.app.state, "audit", None), "auth.lock", "account",
                credentials.username, source=audit_source(request.scope), reason="login_failures",
                operation_id=getattr(request.state, "audit_operation", ""),
            )
        raise HTTPException(401, "账号或密码错误") from None


    request.state.audit_actor = ("account", user.username)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api",
    )
    return public_session(user, False)


@router.get("/me", response_model=SessionUser)
def me(request: Request, db: Database):
    identity = session_identity(db, request.cookies.get(COOKIE_NAME))
    if identity is None:
        raise HTTPException(401, "请先登录或重新登录")
    user, active_session = identity
    return public_session(user, active_session.advanced_access)


@router.put("/debug-mode", response_model=SessionUser)
def set_debug_mode(values: DebugModeInput, request: Request, db: Database):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(401, "请先登录或重新登录")
    # Order the preference update and session revocation in the same SQLite write lock.
    db.execute(text("BEGIN IMMEDIATE"))
    identity = session_identity(db, token)
    if identity is None:
        raise HTTPException(401, "请先登录或重新登录")
    user, active_session = identity
    request.state.audit_actor = ("account", user.username)
    request.state.audit_object = str(user.id)
    if requires_password_change(user):
        raise HTTPException(403, "请先修改密码")
    if not is_builtin_admin(user):
        raise HTTPException(403, "仅 admin 账号可使用暗门调试模式")
    active_session.advanced_access = values.enabled
    db.commit()
    request.state.audit_reason = "enabled" if values.enabled else "disabled"
    return public_session(user, values.enabled)


class ChangePasswordInput(BaseModel):
    current_password: str
    new_password: str


@router.post("/change-password", status_code=204)
def change_password(values: ChangePasswordInput, request: Request, db: Database):
    user = session_user(db, request.cookies.get(COOKIE_NAME))
    if user:
        request.state.audit_actor = ("account", user.username)
        request.state.audit_object = str(user.id)
    if not user or not requires_password_change(user):
        raise HTTPException(403, "无权修改密码")
    if not PASSWORD_HASH.verify(values.current_password, user.password_hash):
        raise HTTPException(400, "当前密码不正确")
    try:
        validate_new_password(values.new_password, user.username)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    user_id, role, previous_hash = user.id, user.role, user.password_hash
    # The verified default password also permits this flow when the stored flag is false.
    # The update below still requires the same hash and an unrevoked session.
    default_password = (
        role == "admin" and user.username == "admin" and values.current_password == "admin"
    )
    replacement = PASSWORD_HASH.hash(values.new_password)
    token = request.cookies.get(COOKIE_NAME)
    db.rollback()
    valid_session = exists(
        select(LoginSession.token_hash).where(
            LoginSession.token_hash == token_digest(token),
            LoginSession.user_id == user_id,
            LoginSession.expires_at > int(time.time()),
        )
    )
    changed = db.execute(
        update(User)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            User.role == role,
            or_(
                User.must_change_password.is_(True),
                default_password,
            ),
            User.password_hash == previous_hash,
            valid_session,
        )
        .values(password_hash=replacement, must_change_password=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise HTTPException(403, "会话或密码已更改，请重新登录")
    db.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/api")
    return response


@router.post("/admin-change-password", status_code=204)
def admin_change_password(values: ChangePasswordInput, request: Request, db: Database):
    user = session_user(db, request.cookies.get(COOKIE_NAME))
    if user:
        request.state.audit_actor = ("account", user.username)
        request.state.audit_object = str(user.id)
    if not user or user.role != "admin" or requires_password_change(user):
        raise HTTPException(403, "需要已登录的管理员")
    if not PASSWORD_HASH.verify(values.current_password, user.password_hash):
        raise HTTPException(400, "当前密码不正确")
    try:
        validate_new_password(values.new_password, user.username)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    user_id, previous_hash = user.id, user.password_hash
    replacement = PASSWORD_HASH.hash(values.new_password)
    token = request.cookies.get(COOKIE_NAME)
    manager = request.app.state.acquisition
    with manager.lock:
        db.rollback()
        db.execute(text("BEGIN IMMEDIATE"))
        current = session_user(db, token)
        if (
            not current
            or current.id != user_id
            or current.role != "admin"
            or requires_password_change(current)
            or current.password_hash != previous_hash
        ):
            db.rollback()
            raise HTTPException(403, "会话或密码已更改，请重新登录")
        active = db.scalar(
            select(AcquisitionSession.id)
            .where(
                AcquisitionSession.owner_id == user_id,
                AcquisitionSession.state.in_(ACTIVE_STATES),
            )
            .limit(1)
        )
        if active:
            db.rollback()
            raise HTTPException(409, "存在活动采集，请先停止并等待保存完成")
        current.password_hash = replacement
        db.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE_NAME,
        path="/api",
        httponly=True,
        secure=request.app.state.settings.cookie_secure,
        samesite="strict",
    )
    return response


@router.post("/logout", status_code=204)
def logout(request: Request, db: Database):
    if request.headers.get("x-eeg-logout-reason") == "idle":
        request.state.audit_reason = "idle"
    else:
        request.state.audit_reason = "manual"
    manager = getattr(request.app.state, "acquisition", None)
    # Serialize the active check and revocation with prepare's session recheck.
    # Otherwise another window can create acquisition after this check but before commit.
    with manager.lock if manager is not None else nullcontext():
        user = session_user(db, request.cookies.get(COOKIE_NAME))
        if user:
            request.state.audit_actor = ("account", user.username)
            request.state.audit_object = str(user.id)
        if manager is not None:
            if user and not requires_password_change(user) and manager.active(user.id) is not None:
                raise HTTPException(409, "存在活动采集，请先停止或取消再退出登录")
        revoke_session(db, request.cookies.get(COOKIE_NAME))
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE_NAME,
        path="/api",
        httponly=True,
        secure=request.app.state.settings.cookie_secure,
        samesite="strict",
    )
    return response
