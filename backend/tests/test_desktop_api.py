import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from eeg_backend.application.auth import create_user
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings


def fixture(tmp_path):
    config = Settings(data_dir=tmp_path / "data")
    initialize_database(config)
    create_user(config, "desktoptest", "Desktop123")
    frontend = tmp_path / "前端 files"
    frontend.mkdir()
    (frontend / "index.html").write_text("<html>LOGIN</html>")
    (frontend / "asset.js").write_text("console.log('asset')")
    context = {"product": "aible-digital-eeg", "protocol": 1, "instance_id": "test", "port": 8123}
    return config, frontend, context


@pytest.mark.parametrize("origin", ["null", "file://"])
def test_desktop_health_identifies_instance(tmp_path, origin):
    config, frontend, context = fixture(tmp_path)
    ready = []
    with TestClient(
        create_app(
            config,
            desktop_context=context,
            frontend_dir=frontend,
            on_ready=lambda: ready.append(True),
        )
    ) as client:
        response = client.get("/api/health", headers={"Origin": origin})
        assert response.json() == {
            "status": "ok",
            "database_path": str(config.database_path),
            "backend_url": "http://127.0.0.1:8123",
            **{k: v for k, v in context.items() if k != "port"},
        }
        assert response.headers["access-control-allow-origin"] == origin
        assert ready == [True]


def test_only_health_accepts_local_bootstrap_probe(tmp_path):
    config, frontend, context = fixture(tmp_path)
    with TestClient(create_app(config, desktop_context=context, frontend_dir=frontend)) as client:
        for origin, status in [
            ("null", 403),
            ("file://", 403),
            ("https://other.example", 403),
            ("http://127.0.0.1:8123", 200),
        ]:
            response = client.post(
                "/api/auth/login",
                json={"username": "desktoptest", "password": "Desktop123"},
                headers={"Origin": origin, "X-EEG-Client": "desktop"},
            )
            assert response.status_code == status
            assert "access-control-allow-origin" not in response.headers


def test_heartbeat_responds_when_sqlite_is_unavailable(tmp_path, monkeypatch):
    config, frontend, context = fixture(tmp_path)

    def unavailable():
        raise SQLAlchemyError("database unavailable")

    with TestClient(create_app(config, desktop_context=context, frontend_dir=frontend)) as client:
        with monkeypatch.context() as patch:
            patch.setattr(client.app.state.engine, "connect", unavailable)
            assert client.get("/api/health").status_code == 503
            response = client.get("/api/heartbeat", headers={"Origin": "null"})
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "instance_id": context["instance_id"]}
        assert response.headers["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in response.headers


def test_static_frontend_resolves_without_cwd_dependency(tmp_path, monkeypatch):
    config, frontend, context = fixture(tmp_path)
    monkeypatch.chdir(tmp_path.parent)
    with TestClient(create_app(config, desktop_context=context, frontend_dir=frontend)) as client:
        assert "LOGIN" in client.get("/").text
        assert "asset" in client.get("/asset.js").text
        assert client.get("/api/unknown").status_code == 404
        assert client.get("/../data/app.sqlite3").status_code == 404


def test_normal_health_keeps_existing_contract(tmp_path):
    config, _, _ = fixture(tmp_path)
    with TestClient(create_app(config)) as client:
        response = client.get("/api/health", headers={"Origin": "null"})
        assert response.json() == {
            "status": "ok", "database_path": str(config.database_path),
            "backend_url": "http://testserver:80",
        }
        assert "access-control-allow-origin" not in response.headers


def test_health_reports_database_used_by_running_engine(tmp_path):
    config, _, _ = fixture(tmp_path)
    actual_path = config.database_path
    with TestClient(create_app(config)) as client:
        # Runtime configuration changes do not switch an already opened engine.
        config.data_dir = tmp_path / "另一目录"
        assert client.get("/api/health").json()["database_path"] == str(actual_path)
        assert client.get("/api/health", headers={"Host": "frontend:5174"}).json()[
            "backend_url"
        ] == "http://testserver:80"


@pytest.mark.parametrize("desktop_tls", [False, True])
def test_file_addresses_require_admin_and_follow_the_running_data_directory(tmp_path, desktop_tls):
    config = Settings(data_dir=tmp_path / "data")
    initialize_database(config)
    initialize_accounts(config)
    create_user(config, "desktoptest", "Desktop123")
    state_file = tmp_path / "运行状态" / "desktop.json"
    context = {
        "product": "aible-digital-eeg", "protocol": 1, "instance_id": "test",
        "port": 8123, "tls": True, "runtime_file": state_file,
    } if desktop_tls else None
    endpoint = "/api/admin/local-service/file-addresses"
    with TestClient(
        create_app(config, desktop_context=context),
        base_url="https://testserver",
        headers={"X-EEG-Client": "desktop"},
    ) as client:
        assert client.get(endpoint).status_code == 401
        for username, password in [("desktoptest", "Desktop123"), ("admin", "admin")]:
            assert client.post("/api/auth/login", json={
                "username": username, "password": password,
            }).status_code == 200
            assert client.get(endpoint).status_code == 403
        assert client.post("/api/auth/change-password", json={
            "current_password": "admin", "new_password": "Admin1234",
        }).status_code == 204
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin1234",
        }).status_code == 200

        response = client.get(endpoint)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        data = (tmp_path / "data").resolve()
        paths = response.json()
        assert {key: paths[key] for key in (
            "data_directory", "database", "records", "messages", "logs", "exports",
        )} == {
            "data_directory": str(data),
            "database": str(data / "app.sqlite3"),
            "records": str(data / "records"),
            "messages": str(data / "messages.sqlite3"),
            "logs": str(data / "logs"),
            "exports": str(data / "exports"),
        }
        expected = {
            "data_directory", "database", "records", "messages", "audit", "keys", "logs", "exports",
        }
        if desktop_tls:
            expected.update({"desktop_state", "electron_profile"})
            assert paths["desktop_state"] == str(state_file)
            assert paths["electron_profile"] == str(data / "electron-profile")
        assert set(paths) == expected
        audit_file = Path(paths["audit"])
        assert audit_file.name == "audit.sqlite3"
        if os.name == "nt":
            profile = Path(os.environ["LOCALAPPDATA"]) / "Aible" / "DigitalEEG"
            assert audit_file.parent.parent == profile / "audit"
            assert Path(paths["keys"]) == profile / "keys"
        else:
            assert audit_file == data / "audit" / "audit.sqlite3"
            assert Path(paths["keys"]) == data.parent / ".digital-eeg-keys"
        assert "records" not in client.get("/api/health").json()
