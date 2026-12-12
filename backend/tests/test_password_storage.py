"""Password storage, migration and concurrent credential changes."""

import hashlib
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient
from pwdlib import PasswordHash

from eeg_backend.application.auth import PASSWORD_HASH, create_user
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
CREDENTIALS = {"username": "doctor", "password": "Doctor123"}
LEGACY = PasswordHash.recommended()


@pytest.fixture
def config(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config)
    create_user(config, **CREDENTIALS)
    return config


def stored_hash(config):
    with sqlite3.connect(config.database_path) as db:
        return db.execute("SELECT password_hash FROM users WHERE username='doctor'").fetchone()[0]


def set_hash(config, value):
    with sqlite3.connect(config.database_path) as db:
        db.execute("UPDATE users SET password_hash=? WHERE username='doctor'", (value,))


def test_new_passwords_use_independent_salted_sm3_records():
    first = PASSWORD_HASH.hash("Doctor123")
    second = PASSWORD_HASH.hash("Doctor123")
    assert first.startswith("$pbkdf2-sm3$v=1$")
    assert first != second
    assert len(first) <= 255
    assert PASSWORD_HASH.verify("Doctor123", first)
    assert not PASSWORD_HASH.verify("Wrong123", first)


@pytest.mark.parametrize(
    "record",
    [
        "",
        "broken",
        "$argon2id$broken",
        "$pbkdf2-sm3$v=2$i=100000$" + "ab" * 16 + "$" + "cd" * 32,
        "$pbkdf2-sm3$v=1$i=999999999999999$" + "ab" * 16 + "$" + "cd" * 32,
        "$pbkdf2-sm3$v=1$i=1$" + "ab" * 16 + "$" + "cd" * 32,
        "$pbkdf2-sm3$v=1$i=0100000$" + "ab" * 16 + "$" + "cd" * 32,
        "$pbkdf2-sm3$v=1$i=100000$" + "AB" * 16 + "$" + "cd" * 32,
        "$pbkdf2-sm3$v=1$i=100000$abc$def",
        "x" * 256,
    ],
)
def test_malformed_records_are_rejected_safely(record):
    assert PASSWORD_HASH.verify("Doctor123", record) is False


def test_legacy_success_upgrades_hash_without_revoking_other_sessions(config):
    old = LEGACY.hash("Doctor123")
    set_hash(config, old)
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, 1, ?)",
            (hashlib.sha256(b"existing-session").hexdigest(), int(time.time()) + 3600),
        )
    with TestClient(create_app(config), headers=HEADERS) as client:
        assert client.post("/api/auth/login", json=CREDENTIALS).status_code == 200
        first_token = client.cookies.get("eeg_session")
        upgraded = stored_hash(config)
        assert upgraded.startswith("$pbkdf2-sm3$v=1$")
        assert PASSWORD_HASH.verify("Doctor123", upgraded)
        with TestClient(client.app, headers=HEADERS) as other:
            assert other.post("/api/auth/login", json=CREDENTIALS).status_code == 200
        assert stored_hash(config) == upgraded
        client.cookies.set("eeg_session", "existing-session", path="/api")
        assert client.get("/api/auth/me").status_code == 200
        client.cookies.set("eeg_session", first_token, path="/api")
        assert client.get("/api/auth/me").status_code == 200


def test_failed_legacy_login_does_not_upgrade(config):
    old = LEGACY.hash("Doctor123")
    set_hash(config, old)
    with TestClient(create_app(config), headers=HEADERS) as client:
        assert (
            client.post("/api/auth/login", json={**CREDENTIALS, "password": "Wrong123"}).status_code
            == 401
        )
    assert stored_hash(config) == old


def test_inflight_legacy_login_cannot_overwrite_reset(config, monkeypatch):
    from eeg_backend.application import auth

    set_hash(config, LEGACY.hash("Doctor123"))
    replacement = PASSWORD_HASH.hash("Reset123")
    verified, resume = Event(), Event()
    original = PASSWORD_HASH.verify

    def delay(password, hashed):
        valid = original(password, hashed)
        if password == "Doctor123":
            verified.set()
            assert resume.wait(timeout=10)
        return valid

    with TestClient(create_app(config), headers=HEADERS) as client:
        monkeypatch.setattr(auth.PASSWORD_HASH, "verify", delay)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(client.post, "/api/auth/login", json=CREDENTIALS)
            try:
                assert verified.wait(timeout=10)
                set_hash(config, replacement)
            finally:
                resume.set()
            assert pending.result().status_code == 401
    assert stored_hash(config) == replacement


def test_legacy_default_admin_false_flag_still_requires_change(tmp_path):
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    config = Settings(data_dir=tmp_path)
    initialize_database(config)
    initialize_accounts(config)
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "UPDATE users SET password_hash=?, must_change_password=0 WHERE username='admin'",
            (LEGACY.hash("admin"),),
        )
    with TestClient(create_app(config), headers=HEADERS) as client:
        response = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        assert response.status_code == 200
        assert response.json()["must_change_password"] is True
        assert client.get("/api/patients").status_code == 403


def test_native_unavailability_never_falls_back_to_legacy(monkeypatch):
    from eeg_backend.runtime import gmssl

    def unavailable():
        raise gmssl.GmsslUnavailable("test runtime unavailable")

    monkeypatch.setattr(gmssl, "get_gmssl", unavailable)
    with pytest.raises(gmssl.GmsslUnavailable):
        PASSWORD_HASH.hash("Doctor123")


def test_inflight_legacy_upgrade_cannot_bypass_new_lock(config, monkeypatch):
    from eeg_backend.application import auth

    old = LEGACY.hash("Doctor123")
    set_hash(config, old)
    verified, resume = Event(), Event()
    original = PASSWORD_HASH.verify

    def delay(password, hashed):
        valid = original(password, hashed)
        verified.set()
        assert resume.wait(timeout=10)
        return valid

    with TestClient(create_app(config), headers=HEADERS) as client:
        monkeypatch.setattr(auth.PASSWORD_HASH, "verify", delay)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(client.post, "/api/auth/login", json=CREDENTIALS)
            try:
                assert verified.wait(timeout=10)
                with sqlite3.connect(config.database_path) as db:
                    db.execute("UPDATE users SET locked_until=?", (int(time.time()) + 300,))
            finally:
                resume.set()
            assert pending.result().status_code == 429
    assert stored_hash(config) == old


def test_known_answer_record_derived_independently_with_openssl_sm3():
    # Independently generated via OpenSSL-backed hashlib.pbkdf2_hmac('sm3').
    record = (
        "$pbkdf2-sm3$v=1$i=10000$000102030405060708090a0b0c0d0e0f$"
        "f0db5518f9b15431e02905ce8832fc547194b3475c4f9dfd55ef4b1269d7d95b"
    )
    assert PASSWORD_HASH.verify("Doctor123", record)
    assert not PASSWORD_HASH.verify("Wrong123", record)
