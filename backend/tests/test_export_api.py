import asyncio
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_acquisition_sessions import recorded, setup  # noqa: F401

from eeg_backend.infrastructure.persistence.models import Examination
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


@pytest.fixture
def api(setup):  # noqa: F811
    manager, request, engine, settings = setup
    recorded(manager, request)
    with Session(engine) as db:
        rid = db.scalar(select(Examination.id))
    app = create_app(settings)
    with TestClient(app, headers=HEADERS) as client:
        client.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
        yield client, f"/api/patients/{request.patient_id}/records/{rid}/exports", app


def create(client, url, fmt="edf"):
    response = client.post(url, json={"format": fmt, "request_key": str(uuid4())})
    assert response.status_code == 202, response.text
    return response.json()


def ready(client, job):
    for _ in range(500):
        view = client.get(f"/api/exports/{job['job_id']}").json()
        if view["state"] in {"ready", "failed", "cancelled"}:
            assert view["state"] == "ready", view
            return view
        time.sleep(0.02)
    pytest.fail("timeout")


def test_create_retry_after_lost_response(api):
    client, url, _ = api
    body = {"format": "edf", "request_key": str(uuid4())}
    first = client.post(url, json=body)
    assert first.status_code == 202
    assert client.post(url, json=body).json()["job_id"] == first.json()["job_id"]


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
def test_status_has_no_local_path_and_download_consumes_the_result(api, fmt):
    client, url, app = api
    job = ready(client, create(client, url, fmt))
    assert "path" not in str(job) and "patient" not in str(job)
    owned = app.state.exports.jobs[job["job_id"]]
    owned.thread.join(5)
    download = client.get(f"/api/exports/{job['job_id']}/download")
    assert download.status_code == 200
    assert f".{fmt}" in download.headers["content-disposition"]
    assert download.content.startswith(b"0       " if fmt == "edf" else b"\xffBIOSEMI")
    assert client.get(f"/api/exports/{job['job_id']}/download").status_code == 404
    assert client.get(f"/api/exports/{job['job_id']}").status_code == 404
    assert not owned.directory.exists()


def test_delete_ready_result_discards_it_instead_of_preserving_a_download_cache(api):
    client, url, app = api
    job = ready(client, create(client, url))
    owned = app.state.exports.jobs[job["job_id"]]
    owned.thread.join(5)
    response = client.delete(f"/api/exports/{job['job_id']}")
    assert response.status_code == 200
    assert response.json()["state"] == "cancelled"
    assert response.json()["filename"] is None
    assert not owned.directory.exists()
    assert client.get(f"/api/exports/{job['job_id']}").status_code == 404
    assert client.get(f"/api/exports/{job['job_id']}/download").status_code == 404


def test_anonymous_and_origin_denied_and_invalid_format(api):
    client, url, _ = api
    assert client.post(url, json={"format": "zip", "request_key": str(uuid4())}).status_code == 422
    assert client.post(url, json={}, headers={"Origin": "http://evil.invalid"}).status_code == 403
    client.cookies.clear()
    assert client.post(url, json={"request_key": str(uuid4())}).status_code == 401
    assert client.get("/api/exports/missing").status_code == 401


def test_deleted_record_cannot_download(api):
    client, url, app = api
    job = ready(client, create(client, url))
    with Session(app.state.engine) as db:
        db.get(Examination, job["record_id"]).deleted_at = 1
        db.commit()
    assert client.get(f"/api/exports/{job['job_id']}/download").status_code == 404
    assert client.get(f"/api/exports/{job['job_id']}").status_code == 404


def test_expired_login_cannot_fetch_result(api):
    client, url, _ = api
    job = ready(client, create(client, url))
    client.cookies.clear()
    assert client.get(f"/api/exports/{job['job_id']}/download").status_code == 401


def test_disconnect_releases_and_retires_the_actual_export_file(api):
    from eeg_backend.api.exports import ExportFileResponse

    client, url, app = api
    job = ready(client, create(client, url))
    manager = app.state.exports
    manager.jobs[job["job_id"]].thread.join(5)
    owner = manager.jobs[job["job_id"]].owner
    lease = manager.acquire_download(owner, job["job_id"])
    response = ExportFileResponse(lease)

    async def send(_):
        raise OSError("disconnected")

    async def receive():
        return {"type": "http.request"}

    with pytest.raises(OSError):
        asyncio.run(
            response(
                {
                    "type": "http",
                    "method": "GET",
                    "headers": [],
                    "extensions": {},
                    "asgi": {"spec_version": "2.4"},
                },
                receive,
                send,
            )
        )
    assert not lease.path.exists()
    assert client.get(f"/api/exports/{job['job_id']}").status_code == 404
    assert client.get(f"/api/exports/{job['job_id']}/download").status_code == 404


def test_health_without_schema_still_503(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        assert client.get("/api/health").status_code == 503


def test_invalid_format_object_is_422(api):
    client, url, _ = api
    assert client.post(url, json={"format": [], "request_key": str(uuid4())}).status_code == 422


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
def test_batch_endpoint_returns_one_zip_and_consumes_it(api, fmt):
    import io
    from zipfile import ZipFile

    from test_export_batch import clone_record

    client, url, app = api
    pid, rid = url.split("/")[3], int(url.split("/")[5])
    other = clone_record(app.state.engine, rid)
    body = {
        "records": [{"patient_id": pid, "record_id": rid}, {"patient_id": pid, "record_id": other}],
        "format": fmt,
        "request_key": str(uuid4()),
    }
    response = client.post("/api/exports/batch", json=body)
    assert response.status_code == 202, response.text
    assert (
        client.post("/api/exports/batch", json=body).json()["job_id"] == response.json()["job_id"]
    )
    job = ready(client, response.json())
    assert job["record_count"] == job["completed_count"] == 2
    download = client.get(f"/api/exports/{job['job_id']}/download")
    assert download.status_code == 200 and ".zip" in download.headers["content-disposition"]
    with ZipFile(io.BytesIO(download.content)) as archive:
        assert len(archive.namelist()) == 2
        assert all(name.endswith(f".{fmt}") for name in archive.namelist())
    assert client.get(f"/api/exports/{job['job_id']}").status_code == 404


def test_batch_rejects_invalid_duplicate_deleted_and_anonymous_requests(api):
    from test_export_batch import clone_record

    client, url, app = api
    pid, rid = url.split("/")[3], int(url.split("/")[5])
    other = clone_record(app.state.engine, rid)
    first = {"patient_id": pid, "record_id": rid}
    second = {"patient_id": pid, "record_id": other}
    valid = {"records": [first, second], "format": "edf", "request_key": str(uuid4())}
    invalid = [
        [],
        [first],
        [first, first],
        [first] * 101,
        [first, {**second, "record_id": 0}],
        [first, {**second, "record_id": "2"}],
        [first, {**second, "patient_id": 2}],
    ]
    for records in invalid:
        assert (
            client.post("/api/exports/batch", json={**valid, "records": records}).status_code == 422
        )
    with Session(app.state.engine) as db:
        db.get(Examination, other).deleted_at = 1
        db.commit()
    assert client.post("/api/exports/batch", json=valid).status_code == 404
    assert app.state.exports.active is None
    assert (
        client.post(
            "/api/exports/batch", json=valid, headers={"Origin": "http://evil.invalid"}
        ).status_code
        == 403
    )
    client.cookies.clear()
    assert client.post("/api/exports/batch", json=valid).status_code == 401


def test_batch_audit_maps_creation_to_opaque_export_without_patient_data():
    from eeg_backend.api.audit_capture import AuditCapture

    class Service:
        def __init__(self):
            self.events = []

        def record(self, event):
            self.events.append(vars(event))

    service = Service()
    job_id = str(uuid4())

    async def endpoint(scope, receive, send):
        scope["state"]["audit_related"] = job_id
        scope["state"]["audit_object"] = job_id
        await send({"type": "http.response.start", "status": 202, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def send(message):
        pass

    async def receive():
        return {"type": "http.request"}

    asyncio.run(
        AuditCapture(endpoint, service)(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/exports/batch",
                "headers": [],
                "client": ("127.0.0.1", 1),
            },
            receive,
            send,
        )
    )
    assert any(
        event["action"] == "export.request"
        and event["object_type"] == "export"
        and event["object_id"] == job_id
        for event in service.events
    )
