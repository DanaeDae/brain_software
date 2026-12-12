import hashlib
import secrets
import time
from functools import lru_cache

from sqlalchemy import case, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from eeg_backend.domain.auth import LoginInput, validate_new_password, validate_new_username
from eeg_backend.infrastructure.persistence.database import build_engine
from eeg_backend.infrastructure.persistence.models import LoginSession, User
from eeg_backend.infrastructure.security.passwords import PasswordService
from eeg_backend.runtime.settings import Settings

PASSWORD_HASH = PasswordService()


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return PASSWORD_HASH.hash(secrets.token_urlsafe(24))


@lru_cache(maxsize=128)
def _is_default_password(password_hash: str) -> bool:
    # Hash-keyed caching avoids repeated password derivation during session/stream checks.
    # A password reset changes the key and is checked immediately.
    return PASSWORD_HASH.verify("admin", password_hash)


def is_builtin_admin(user: User) -> bool:
    return user.username == "admin" and user.role == "admin"


def requires_password_change(user: User) -> bool:
    return user.must_change_password or (
        is_builtin_admin(user) and _is_default_password(user.password_hash)
    )


class InvalidCredentials(Exception):
    def __init__(self, *, newly_locked=False):
        self.newly_locked = newly_locked


class AccountLocked(Exception):
    pass


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(settings: Settings, username: str, password: str) -> None:
    LoginInput(username=username, password=password)
    validate_new_username(username)
    validate_new_password(password, username)
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            db.add(User(username=username, password_hash=PASSWORD_HASH.hash(password)))
            try:
                db.commit()
            except IntegrityError as error:
                db.rollback()
                raise ValueError("账号已存在，不会覆盖已有密码") from error
    finally:
        engine.dispose()


def authenticate(
    db: Session, credentials: LoginInput, previous_token: str | None, ttl: int,
) -> tuple[User, str]:
    user = db.scalar(select(User).where(User.username == credentials.username))
    valid = PASSWORD_HASH.verify(
        credentials.password, user.password_hash if user else _dummy_hash()
    )
    if user is None:
        raise InvalidCredentials
    user_id, verified_hash = user.id, user.password_hash
    replacement = (
        PASSWORD_HASH.hash(credentials.password)
        if valid and PASSWORD_HASH.needs_upgrade(verified_hash)
        else verified_hash
    )
    # Release the read snapshot before competing for SQLite's write lock.
    db.rollback()
    now = int(time.time())
    attempts = case((User.locked_until > 0, 1), else_=User.failed_attempts + 1)
    result = db.execute(
        update(User)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            User.locked_until <= now,
            User.password_hash == verified_hash,
        )
        .values(
            password_hash=replacement,
            failed_attempts=0 if valid else attempts,
            locked_until=0 if valid else case((attempts >= 5, now + 300), else_=0),
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        current = db.get(User, user_id)
        if current and current.is_active and current.locked_until > now:
            raise AccountLocked
        raise InvalidCredentials
    if not valid:
        newly_locked = db.scalar(select(User.locked_until).where(User.id == user_id)) > now
        db.commit()
        raise InvalidCredentials(newly_locked=newly_locked)
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    if previous_token:
        revoke_session(db, previous_token)
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=token_digest(token), user_id=user_id, expires_at=now + ttl))
    db.commit()
    return user, token


def session_identity(db: Session, token: str | None) -> tuple[User, LoginSession] | None:
    if not token or len(token) > 256:
        return None
    identity = db.execute(
        select(User, LoginSession)
        .join(LoginSession)
        .where(
            LoginSession.token_hash == token_digest(token),
            LoginSession.expires_at > int(time.time()),
            User.is_active.is_(True),
        )
    ).one_or_none()
    return (identity[0], identity[1]) if identity is not None else None


def session_user(db: Session, token: str | None) -> User | None:
    identity = session_identity(db, token)
    return identity[0] if identity is not None else None


def revoke_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == token_digest(token)))
