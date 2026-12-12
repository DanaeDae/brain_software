import hashlib
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient

from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
CREDENTIALS = {"username": "demo", "password": "Demo123456"}


def test_login_endpoint_rejects_unknown_credentials(tmp_path):
    from eeg_backend.infrastructure.persistence.database import initialize_database

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/auth/login", json=CREDENTIALS, headers=HEADERS)
    assert response.status_code == 401


@pytest.fixture
def settings(tmp_path):
    from eeg_backend.application.auth import create_user
    from eeg_backend.infrastructure.persistence.database import initialize_database

    config = Settings(data_dir=tmp_path)
    initialize_database(config)
    create_user(config, **CREDENTIALS)
    return config


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), headers=HEADERS) as instance:
        yield instance


def login(client):
    return client.post("/api/auth/login", json=CREDENTIALS)


@pytest.fixture
def admin_login(client, settings):
    credentials = {**CREDENTIALS, "username": "admin"}
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE users SET username = 'admin', role = 'admin' WHERE username = 'demo'")
    return lambda: client.post("/api/auth/login", json=credentials)


def test_debug_switch_is_scoped_to_the_current_login(client, admin_login):
    endpoint = "/api/auth/debug-mode"
    assert client.put(endpoint, json={"enabled": True}).status_code == 401
    assert admin_login().json()["advanced_access"] is False
    initial_cookie = client.cookies.get("eeg_session")
    result = client.put(endpoint, json={"enabled": True})
    assert result.status_code == 200
    assert result.json()["advanced_access"] is True
    assert result.json()["username"] == "admin"
    assert client.cookies.get("eeg_session") == initial_cookie
    assert client.get("/api/auth/me").json()["advanced_access"] is True
    assert client.put(endpoint, json={"enabled": False}).json()["advanced_access"] is False
    assert client.get("/api/auth/me").json()["advanced_access"] is False
    assert client.put(endpoint, json={"enabled": True}).status_code == 200
    assert client.post("/api/auth/logout").status_code == 204
    assert client.put(endpoint, json={"enabled": True}).status_code == 401
    assert admin_login().json()["advanced_access"] is False


@pytest.mark.parametrize("role", ["doctor", "admin"])
def test_other_accounts_cannot_change_debug_mode(client, settings, role):
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE users SET role = ? WHERE username = 'demo'", (role,))
    assert login(client).json()["role"] == role
    for enabled in (True, False):
        assert client.put("/api/auth/debug-mode", json={"enabled": enabled}).status_code == 403


def test_legacy_debug_state_is_ignored_for_other_accounts(client, settings):
    assert login(client).status_code == 200
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE sessions SET advanced_access = 1")
    assert client.get("/api/auth/me").json()["advanced_access"] is False


def test_debug_switch_keeps_password_change_and_origin_guards(client, settings, admin_login):
    endpoint = "/api/auth/debug-mode"
    assert admin_login().status_code == 200
    assert client.put(
        endpoint, json={"enabled": True}, headers={"Origin": "https://untrusted.example"},
    ).status_code == 403
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE users SET must_change_password = 1")
    blocked = client.put(endpoint, json={"enabled": True})
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "请先修改密码"
    assert client.get("/api/auth/me").json()["advanced_access"] is False


def test_old_preauth_debug_endpoint_is_removed(client):
    result = client.post("/api/auth/advanced-access", json={"password": "Example123"})
    assert result.status_code == 404


def test_auth_validation_does_not_echo_passwords(client):
    invalid = "sensitive invalid input"
    response = client.post("/api/auth/login", json={**CREDENTIALS, "password": invalid})
    assert response.status_code == 422
    assert invalid not in response.text


def test_correct_login_sets_private_cookie_and_returns_public_user(client, settings):
    response = login(client)
    assert response.status_code == 200
    assert response.json() == {
        "id": 1,
        "username": "demo",
        "role": "doctor",
        "must_change_password": False,
        "advanced_access": False,
    }
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api" in cookie
    assert "Max-Age=28800" in cookie
    assert "no-store" in response.headers["cache-control"]
    assert client.get("/api/auth/me").json() == {
        "id": 1,
        "username": "demo",
        "role": "doctor",
        "must_change_password": False,
        "advanced_access": False,
    }
    with sqlite3.connect(settings.database_path) as db:
        password_hash = db.execute("SELECT password_hash FROM users").fetchone()[0]
        token_hash = db.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert password_hash.startswith("$pbkdf2-sm3$v=1$")
    assert CREDENTIALS["password"] not in password_hash
    assert token_hash == hashlib.sha256(client.cookies.get("eeg_session").encode()).hexdigest()


@pytest.mark.parametrize("username", ["demo", "nobody"])
def test_bad_credentials_do_not_issue_a_session(client, username):
    response = client.post("/api/auth/login", json={"username": username, "password": "Wrong123"})
    assert response.status_code == 401
    assert response.json()["detail"] == "账号或密码错误"
    assert "eeg_session" not in client.cookies


@pytest.mark.parametrize(
    "payload",
    [
        {"username": "", "password": ""},
        {"username": "用户", "password": "Demo123456"},
        {"username": "demo", "password": "hello world"},
        {"username": "a" * 65, "password": "Demo123456"},
        {"username": "demo", "password": "a" * 129},
    ],
)
def test_invalid_input_is_rejected(client, payload):
    assert client.post("/api/auth/login", json=payload).status_code == 422


def test_workstation_identity_requires_a_session(client):
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.set("eeg_session", "forged", path="/api")
    assert client.get("/api/auth/me").status_code == 401


def test_logout_revokes_the_server_session(client):
    login(client)
    old_cookie = client.cookies.get("eeg_session")
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.set("eeg_session", old_cookie, path="/api")
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/logout").status_code == 204


def test_expired_session_is_rejected(client, settings):
    login(client)
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE sessions SET expires_at = ?", (int(time.time()) - 1,))
    assert client.get("/api/auth/me").status_code == 401


def test_disabled_account_cannot_login_or_reuse_session(client, settings):
    login(client)
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE users SET is_active = 0")
    assert client.get("/api/auth/me").status_code == 401
    assert login(client).status_code == 401


def test_account_is_temporarily_locked_after_five_failures(client, settings):
    for _ in range(5):
        assert (
            client.post(
                "/api/auth/login", json={"username": "demo", "password": "Wrong123"}
            ).status_code
            == 401
        )
    assert login(client).status_code == 429
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE users SET locked_until = ?", (int(time.time()) - 1,))
    assert login(client).status_code == 200


def test_successful_login_rotates_current_session(client):
    login(client)
    old_cookie = client.cookies.get("eeg_session")
    assert login(client).status_code == 200
    assert client.cookies.get("eeg_session") != old_cookie
    client.cookies.set("eeg_session", old_cookie, path="/api")
    assert client.get("/api/auth/me").status_code == 401


def test_concurrent_failures_cannot_clear_account_lock(client, monkeypatch):
    from eeg_backend.application import auth

    wrong = {"username": "demo", "password": "Wrong123"}
    for _ in range(4):
        assert client.post("/api/auth/login", json=wrong).status_code == 401
    barrier = Barrier(2)
    original_verify = auth.PASSWORD_HASH.verify

    def overlapping_verify(*args, **kwargs):
        valid = original_verify(*args, **kwargs)
        barrier.wait(timeout=5)
        return valid

    with monkeypatch.context() as patch:
        patch.setattr(auth.PASSWORD_HASH, "verify", overlapping_verify)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda _: client.post("/api/auth/login", json=wrong).status_code,
                    range(2),
                )
            )
    assert all(status in {401, 429} for status in results)
    assert login(client).status_code == 429


def test_inflight_correct_login_cannot_bypass_new_account_lock(client, monkeypatch):
    from eeg_backend.application import auth

    wrong = {"username": "demo", "password": "Wrong123"}
    for _ in range(4):
        assert client.post("/api/auth/login", json=wrong).status_code == 401
    verified, resume = Event(), Event()
    original_verify = auth.PASSWORD_HASH.verify

    def delayed_correct_verify(password, hashed):
        valid = original_verify(password, hashed)
        if password == "Demo123456":
            verified.set()
            assert resume.wait(timeout=5)
        return valid

    with monkeypatch.context() as patch:
        patch.setattr(auth.PASSWORD_HASH, "verify", delayed_correct_verify)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(login, client)
            try:
                assert verified.wait(timeout=5)
                assert client.post("/api/auth/login", json=wrong).status_code == 401
            finally:
                resume.set()
            assert pending.result().status_code == 429


def test_write_endpoints_reject_untrusted_browser_requests(client):
    assert (
        client.post(
            "/api/auth/login", json=CREDENTIALS, headers={"Origin": "https://evil.example"}
        ).status_code
        == 403
    )
    with TestClient(client.app) as plain:
        assert plain.post("/api/auth/login", json=CREDENTIALS).status_code == 403
        assert plain.post("/api/auth/logout").status_code == 403


def test_initialization_does_not_reset_accounts(settings):
    from eeg_backend.application.auth import create_user
    from eeg_backend.infrastructure.persistence.database import initialize_database

    initialize_database(settings)
    with pytest.raises(ValueError, match="已存在"):
        create_user(settings, "demo", "Different123")
    with TestClient(create_app(settings), headers=HEADERS) as client:
        assert login(client).status_code == 200


def test_health_checks_initialized_database(client):
    assert client.get("/api/health").json() == {
        "status": "ok",
        "database_path": str(client.app.state.settings.database_path),
        "backend_url": "http://testserver:80",
    }


def test_health_reports_uninitialized_database_without_creating_schema(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        assert client.get("/api/health").status_code == 503


def test_secure_cookie_can_be_enabled(settings):
    settings.cookie_secure = True
    with TestClient(create_app(settings), headers=HEADERS, base_url="https://testserver") as client:
        assert "Secure" in login(client).headers["set-cookie"]
