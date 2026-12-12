import io
import json
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_acquisition_sessions import recorded, setup  # noqa: F401

from eeg_backend.infrastructure.persistence.models import Examination
from eeg_backend.main import create_app

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


def test_ab32_record_is_available_for_playback_download_and_export(setup):  # noqa: F811
    manager, request, engine, settings = setup
    completed = recorded(manager, request)
    with Session(engine) as db:
        record_id = db.scalar(select(Examination.id))
    with TestClient(create_app(settings), headers=HEADERS) as client:
        assert client.post(
            "/api/auth/login", json={"username": "demo", "password": "Demo123456"},
        ).status_code == 200
        records = f"/api/patients/{request.patient_id}/records"
        [record] = client.get(records).json()
        assert record["id"] == record_id
        assert record["available"] is True
        assert record["source_type"] == "ab32_test"
        assert record["eeg_number"] == completed.examination_code

        path = f"{records}/{record_id}"
        playback = client.get(f"{path}/playback")
        assert playback.status_code == 200, playback.text
        assert playback.json()["descriptor"]["source_type"] == "ab32_test"
        assert playback.json()["sample_count"] == completed.sample_count
        assert client.get(
            f"{path}/playback/samples", params={"start_sample": 0, "count": 1},
        ).status_code == 200

        response = client.get(f"{path}/download")
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert set(archive.namelist()) == {
                "manifest.json",
                "samples.bin",
                "timestamps.bin",
                "events.jsonl",
                "blocks.jsonl",
            }
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["descriptor"]["source_type"] == "ab32_test"
            assert manifest["snapshot"]["examination_code"] == completed.examination_code
        source = client.app.state.exports._source(1, request.patient_id, record_id)
        assert source.source_type == "ab32_test"

        with Session(engine) as db:
            db.get(Examination, record_id).source_type = "synthetic"
            db.commit()
        assert client.get(f"{path}/playback").status_code == 409
        assert client.get(f"{path}/download").status_code == 409


def test_archive_path_cannot_escape_storage(tmp_path):
    from eeg_backend.application.patients import record_path
    from eeg_backend.runtime.settings import Settings

    record = Examination(storage_key="../outside")
    (tmp_path / "outside").mkdir()
    assert record_path(record, Settings(data_dir=tmp_path)) is None


def test_archive_download_disconnect_cleans_temp_file(tmp_path):
    import asyncio

    import pytest

    from eeg_backend.api.patients import TemporaryFileResponse

    path = tmp_path / "download.zip"
    path.write_bytes(b"archive")
    response = TemporaryFileResponse(path)

    async def send(message):
        raise OSError("connection lost")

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
    assert not path.exists()
