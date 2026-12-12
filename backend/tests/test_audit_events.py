import time
from uuid import uuid4

from capture_fixture import install_capture_fixture, pair_capture_fixture
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from eeg_backend.application.auth import create_user
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings


def test_login_and_patient_events_use_verified_actor_and_hide_payload(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    initialize_database(settings)
    create_user(settings, "doctor", "Doctor123")
    app = create_app(settings)
    with TestClient(app, headers={"X-EEG-Client": "desktop"}) as client:
        assert client.post("/api/auth/login", json={
            "username": "doctor", "password": "Wrong123",
        }).status_code == 401
        assert client.post("/api/auth/login", json={
            "username": "doctor", "password": "Doctor123",
        }).status_code == 200
        assert client.get("/api/patients", params={"name": "敏感名字"}).status_code == 200
        for _ in range(100):
            store = app.state.audit.store
            items = store.query({}, offset=0, limit=20)[0] if store else []
            if len(items) == 3:
                break
            time.sleep(0.03)
        assert {(x["action"], x["actor_type"], x["result"]) for x in items} == {
            ("auth.login", "anonymous", "denied"),
            ("auth.login", "account", "success"),
            ("patient.list", "account", "success"),
        }
        assert items[0]["actor"] == "doctor"
        assert "Wrong123" not in repr(items)
        assert "敏感名字" not in repr(items)


def test_audit_storage_failure_does_not_block_delete_or_account_creation(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    initialize_database(settings)
    from eeg_backend.application.bootstrap_accounts import initialize_accounts

    initialize_accounts(settings)

    def unavailable(_):
        raise PermissionError("audit path unavailable")

    monkeypatch.setattr("eeg_backend.main.open_audit_store", unavailable)
    app = create_app(settings)
    with TestClient(app, headers={"X-EEG-Client": "desktop"}) as client:
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "admin",
        }).status_code == 200
        assert client.post("/api/auth/change-password", json={
            "current_password": "admin", "new_password": "Admin1234",
        }).status_code == 204
        assert client.post("/api/auth/login", json={
            "username": "admin", "password": "Admin1234",
        }).status_code == 200
        assert client.post("/api/admin/users", json={
            "username": "doctor",
        }).status_code == 201
        patient = client.post("/api/patients", json={
            "name": "测试患者", "birth_date": "2000-01-01", "sex": "male",
            "disease_type": "待评估", "onset_date": "2020-01-01",
        })
        assert patient.status_code == 201
        identity = patient.json()["id"]
        with Session(app.state.engine) as db:
            pair_capture_fixture(db)
            db.commit()
        manager = app.state.acquisition
        install_capture_fixture(manager)
        session = client.post("/api/acquisition/sessions", json={
            "patient_id": identity, "request_key": str(uuid4()), "channel_count": 16,
            "sample_rate_hz": 250, "gain": 12, "reference": "ears",
        })
        assert session.status_code == 201
        session_id = session.json()["id"]
        manager._wait(1, session_id, {"ready"})
        path = f"/api/acquisition/sessions/{session_id}"
        assert client.post(path + "/start").status_code == 200
        time.sleep(0.15)
        assert client.post(path + "/stop").status_code == 200
        manager._wait(1, session_id, {"completed"})
        records = client.get(f"/api/patients/{identity}/records").json()
        record_path = f"/api/patients/{identity}/records/{records[0]['id']}"
        downloaded = client.get(record_path + "/download")
        assert downloaded.status_code == 200
        assert downloaded.content.startswith(b"PK")
        assert client.post("/api/patients/delete", json={"ids": [identity]}).status_code == 204
        assert client.get(f"/api/patients/{identity}").status_code == 404
        assert client.get("/api/admin/audit/events").status_code == 503


def test_partial_asgi_file_send_is_not_reported_as_complete():
    import asyncio
    from types import SimpleNamespace

    from eeg_backend.api.audit_capture import AuditCapture

    events = []
    scope = {
        "type": "http", "path": "/integration/v1/files", "method": "GET",
        "client": ("192.0.2.10", 12345), "state": {},
    }

    async def response(scope, receive, send):
        scope["state"]["principal"] = SimpleNamespace(id=12)
        scope["state"]["audit_object"] = "42"
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"content-length", b"16")]})
        await send({"type": "http.response.body", "body": b"abc", "more_body": False})

    async def send(_):
        pass

    asyncio.run(AuditCapture(response, SimpleNamespace(record=events.append))(scope, None, send))
    assert [(e.actor, e.source, e.object_id, e.result) for e in events] == [
        ("12", "192.0.2.10", "42", "started"), ("12", "192.0.2.10", "42", "interrupted"),
    ]


def test_early_file_disconnect_and_range_have_distinct_results():
    import asyncio
    from types import SimpleNamespace

    from eeg_backend.api.audit_capture import AuditCapture

    async def scenario(interrupted):
        events = []
        first_chunk = asyncio.Event()
        observed = asyncio.Event()
        scope = {
            "type": "http", "path": "/api/exports/123/download", "method": "GET",
            "client": ("127.0.0.1", 12345), "state": {},
        }

        async def response(_scope, _receive, send):
            await send({"type": "http.response.start", "status": 206,
                        "headers": [(b"content-length", b"6")]})
            await send({"type": "http.response.body", "body": b"abc", "more_body": True})
            first_chunk.set()
            if interrupted:
                await observed.wait()
            await send({"type": "http.response.body", "body": b"def", "more_body": False})

        async def receive():
            await first_chunk.wait()
            if not interrupted:
                await asyncio.Future()
            asyncio.get_running_loop().call_soon(observed.set)
            return {"type": "http.disconnect"}

        async def send(_):
            pass

        await AuditCapture(response, SimpleNamespace(record=events.append))(scope, receive, send)
        return [event.result for event in events]

    assert asyncio.run(scenario(False)) == ["started", "range_sent"]
    assert asyncio.run(scenario(True)) == ["started", "interrupted"]
