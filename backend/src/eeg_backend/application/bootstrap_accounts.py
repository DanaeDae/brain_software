"""Provision the initial administrator exactly once per new installation."""

from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from eeg_backend.application.auth import PASSWORD_HASH
from eeg_backend.infrastructure.persistence.database import build_engine
from eeg_backend.infrastructure.persistence.models import User
from eeg_backend.runtime.settings import Settings


class BootstrapConfigError(ValueError):
    """Initialization error safe to present to the user."""


def initialize_accounts(settings: Settings, config_path: Path | None = None) -> list[str]:
    # config_path is retained for callers of the old interface but is never read.
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            db.execute(text("BEGIN IMMEDIATE"))
            initialized = db.execute(
                text("SELECT initialized FROM installation_state WHERE id = 1")
            ).scalar_one()
            if initialized:
                db.commit()
                return []
            existing = db.scalar(select(User.id).limit(1))
            created = [] if existing is not None else ["admin"]
            if created:
                db.add(
                    User(
                        username="admin",
                        password_hash=PASSWORD_HASH.hash("admin"),
                        role="admin",
                        must_change_password=True,
                    )
                )
            db.execute(text("UPDATE installation_state SET initialized = 1 WHERE id = 1"))
            db.commit()
            return created
    finally:
        engine.dispose()
