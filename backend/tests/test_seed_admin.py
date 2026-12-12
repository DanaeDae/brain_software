import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.application.auth import PASSWORD_HASH, create_user
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import User
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

ROOT = Path(__file__).resolve().parents[2]


def run_script(directory):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "seed_admin.py")],
        cwd=ROOT,
        env={**os.environ, "EEG_DATA_DIR": str(directory)},
        capture_output=True,
        text=True,
        check=True,
    )


def test_script_initializes_database_and_creates_hashed_admin_login(tmp_path):
    run_script(tmp_path)
    settings = Settings(data_dir=tmp_path)
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            user = db.scalar(select(User).where(User.username == "admin"))
            assert user is not None and user.is_active
            assert user.password_hash != "admin"
            assert PASSWORD_HASH.verify("admin", user.password_hash)
    finally:
        engine.dispose()
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "admin"},
            headers={"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"},
        )
        assert response.status_code == 200, response.text


def test_script_preserves_existing_admin_and_other_accounts(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    engine = build_engine(settings)
    with Session(engine) as db:
        db.add(
            User(username="admin", password_hash=PASSWORD_HASH.hash("Existing123"), role="admin")
        )
        db.commit()
    engine.dispose()
    create_user(settings, "other", "Other1234")
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            before = {u.username: u.password_hash for u in db.scalars(select(User))}
        result = run_script(tmp_path)
        assert "已存在" in result.stdout
        with Session(engine) as db:
            after = {u.username: u.password_hash for u in db.scalars(select(User))}
        assert after == before
    finally:
        engine.dispose()
