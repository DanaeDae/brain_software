from fastapi.testclient import TestClient

from eeg_backend.application.auth import create_user
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings


def test_audit_requires_admin_and_exports_filtered_records(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    initialize_database(settings)
    initialize_accounts(settings)
    create_user(settings, "doctor", "Doctor123")
    with TestClient(create_app(settings), headers={"X-EEG-Client": "desktop"}) as client:
        url = "/api/admin/audit/events"
        assert client.get(url).status_code == 401
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "admin",
        }).status_code == 200
        assert client.get(url).status_code == 403
        assert client.post("/api/auth/change-password", json={
            "current_password": "admin", "new_password": "Admin1234",
        }).status_code == 204
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin1234",
        }).status_code == 200
        page = client.get(url, params={"action": "auth.login"})
        assert page.status_code == 200
        assert page.json()["total"] >= 1
        exported = client.get("/api/admin/audit/export", params={"action": "auth.login"})
        assert exported.status_code == 200
        assert "auth.login" in exported.text
        assert "Admin1234" not in exported.text
        assert client.post("/api/auth/logout").status_code == 204
        assert client.post("/api/auth/login", json={
            "username": "doctor", "password": "Doctor123",
        }).status_code == 200
        assert client.get(url).status_code == 403
        assert client.get("/api/admin/audit/export").status_code == 403
        assert client.get("/api/admin/messages").status_code == 403
