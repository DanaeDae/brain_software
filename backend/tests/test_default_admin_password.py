"""Default administrator credentials must be restricted independently of stored flags."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from eeg_backend.application.auth import PASSWORD_HASH, create_user
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


@pytest.fixture
def config(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config)
    initialize_accounts(config)
    return config


def set_password_state(config, *, password=None, required=False):
    with sqlite3.connect(config.database_path) as db:
        if password is not None:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE username = 'admin'",
                (PASSWORD_HASH.hash(password),),
            )
        db.execute(
            "UPDATE users SET must_change_password = ? WHERE username = 'admin'",
            (required,),
        )


@pytest.mark.parametrize("stored_flag", [False, True])
def test_default_password_login_requires_change_regardless_of_flag(config, stored_flag):
    set_password_state(config, required=stored_flag)
    with TestClient(create_app(config), headers=HEADERS) as client:
        response = client.post(
            "/api/auth/login", json={"username": "admin", "password": "admin"}
        )
        assert response.status_code == 200
        assert response.json()["must_change_password"] is True
        assert client.get("/api/auth/me").json()["must_change_password"] is True
        for path in ["/api/patients", "/api/admin/users", "/api/acquisition/sessions/exit-status"]:
            assert client.get(path).status_code == 403


def test_clearing_flag_cannot_bypass_session_guard_or_block_required_password_change(config):
    with TestClient(create_app(config), headers=HEADERS) as client:
        client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        set_password_state(config, required=False)
        assert client.get("/api/auth/me").json()["must_change_password"] is True
        assert client.get("/api/patients").status_code == 403
        assert client.post(
            "/api/auth/change-password",
            json={"current_password": "wrong", "new_password": "NewAdmin123"},
        ).status_code == 400
        assert client.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "NewAdmin123"},
        ).status_code == 204
        assert client.get("/api/auth/me").status_code == 401
        response = client.post(
            "/api/auth/login", json={"username": "admin", "password": "NewAdmin123"}
        )
        assert response.status_code == 200
        assert response.json()["must_change_password"] is False
        assert client.get("/api/patients").status_code == 200


def test_reset_to_default_password_restricts_existing_session_and_revokes_it_after_change(config):
    set_password_state(config, password="GoodAdmin123", required=False)
    app = create_app(config)
    with TestClient(app, headers=HEADERS) as client, TestClient(app, headers=HEADERS) as other:
        assert client.post(
            "/api/auth/login", json={"username": "admin", "password": "GoodAdmin123"}
        ).json()["must_change_password"] is False
        assert client.get("/api/patients").status_code == 200
        other.cookies.update(client.cookies)
        set_password_state(config, password="admin", required=False)
        assert client.get("/api/auth/me").json()["must_change_password"] is True
        assert client.get("/api/patients").status_code == 403
        assert other.get("/api/admin/users").status_code == 403
        assert client.post(
            "/api/auth/admin-change-password",
            json={"current_password": "admin", "new_password": "NextAdmin123"},
        ).status_code == 403
        assert client.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "NextAdmin123"},
        ).status_code == 204
        assert other.get("/api/auth/me").status_code == 401
        response = client.post(
            "/api/auth/login", json={"username": "admin", "password": "NextAdmin123"}
        )
        assert response.status_code == 200
        assert response.json()["must_change_password"] is False
        assert client.get("/api/patients").status_code == 200


def test_legacy_doctor_password_is_not_treated_as_default_admin_password(config):
    create_user(config, "doctor", "Doctor123")
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "UPDATE users SET password_hash = ? WHERE username = 'doctor'",
            (PASSWORD_HASH.hash("admin"),),
        )
    with TestClient(create_app(config), headers=HEADERS) as client:
        response = client.post(
            "/api/auth/login", json={"username": "doctor", "password": "admin"}
        )
        assert response.status_code == 200
        assert response.json()["must_change_password"] is False
        assert client.get("/api/patients").status_code == 200
