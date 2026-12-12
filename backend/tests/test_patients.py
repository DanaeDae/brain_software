import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError, TimeoutError

from eeg_backend.application.auth import create_user
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
PAYLOAD = {
    "name": "测试患者甲",
    "birth_date": "1990-01-01",
    "sex": "male",
    "disease_type": "待评估",
    "onset_date": "2020-06-01",
    "clinical_notes": "测试诊断意见",
}


@pytest.fixture
def config(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "demo", "Demo123456")
    return settings


@pytest.fixture
def client(config):
    with TestClient(create_app(config), headers=HEADERS) as instance:
        assert (
            instance.post(
                "/api/auth/login",
                json={
                    "username": "demo",
                    "password": "Demo123456",
                },
            ).status_code
            == 200
        )
        yield instance


def create_patient(client, **overrides):
    response = client.post("/api/patients", json={**PAYLOAD, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def test_keyword_search_matches_name_or_id_with_pagination(client):
    first = create_patient(client, name="王123")
    second = create_patient(client, name="陈医生")
    by_name = client.get("/api/patients", params={"keyword": "王123"})
    assert by_name.status_code == 200
    assert [row["id"] for row in by_name.json()["items"]] == [first["id"]]
    by_id = client.get("/api/patients", params={"keyword": second["id"]})
    assert [row["id"] for row in by_id.json()["items"]] == [second["id"]]


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        pytest.param(sqlite3.SQLITE_LOCKED_SHAREDCACHE, 503, "database_busy", id="locked"),
        pytest.param(sqlite3.SQLITE_CANTOPEN, 503, "database_unavailable", id="cannot-open"),
        pytest.param("pool_timeout", 503, "database_timeout", id="pool-timeout"),
        pytest.param("invalidated", 503, "database_unavailable", id="invalidated"),
        pytest.param(sqlite3.SQLITE_FULL, 507, "database_storage_full", id="storage-full"),
        pytest.param(sqlite3.SQLITE_ERROR, 500, "database_error", id="invalid-sql"),
        pytest.param(sqlite3.SQLITE_CORRUPT, 500, "database_error", id="corrupt"),
    ],
)
def test_patient_query_database_errors_are_classified(
    client, monkeypatch, caplog, failure, status, code,
):
    def fail(_db, _filters):
        if failure == "pool_timeout":
            raise TimeoutError("private driver details")
        original = sqlite3.OperationalError("private driver details")
        original.sqlite_errorcode = failure if isinstance(failure, int) else sqlite3.SQLITE_IOERR
        raise OperationalError(
            "SELECT private_column FROM private_table", {"filter": "private parameter"},
            original, connection_invalidated=failure == "invalidated",
        )

    with monkeypatch.context() as context:
        context.setattr("eeg_backend.application.patients.list_patients", fail)
        response = client.get("/api/patients")

    assert response.status_code == status
    assert response.json()["code"] == code
    assert response.json()["detail"]
    assert "private" not in response.text and "private" not in caplog.text
    result = client.get("/api/patients", params={"keyword": "无对应结果的患者"})
    assert result.status_code == 200
    assert result.json()["items"] == []


@pytest.mark.parametrize(
    ("name", "query"),
    [
        ("测试患者", "测试患者1"),
        ("测试患者1", "测试患者11"),
        ("9999999", "99999991"),
        ("测试%_", "测试%_1"),
        ("甲" * 64, "甲" * 64 + "1"),
    ],
)
def test_keyword_search_matches_the_exact_numbered_display_name(client, name, query):
    first = create_patient(client, name=name)
    for _ in range(2):
        response = client.post(
            "/api/patients?confirm_duplicate=true", json={**PAYLOAD, "name": name}
        )
        assert response.status_code == 201, response.text
    expected = (first["id"], query)
    matching = client.get("/api/patients", params={"keyword": query, "page_size": 1})
    assert matching.status_code == 200, matching.text
    result = matching.json()
    assert result["total"] == 1
    assert [(row["id"], row["display_name"]) for row in result["items"]] == [expected]
    second_page = client.get(
        "/api/patients", params={"keyword": query, "page_size": 1, "page": 2}
    ).json()
    assert second_page["total"] == 1 and second_page["items"] == []


def test_keyword_search_follows_current_display_name_after_delete_and_rename(client):
    first = create_patient(client, name="测试患者")
    second = client.post(
        "/api/patients?confirm_duplicate=true", json={**PAYLOAD, "name": "测试患者"}
    ).json()
    third = client.post(
        "/api/patients?confirm_duplicate=true", json={**PAYLOAD, "name": "测试患者"}
    ).json()
    assert client.post("/api/patients/delete", json={"ids": [first["id"]]}).status_code == 204
    result = client.get("/api/patients", params={"keyword": "测试患者1"}).json()
    assert [row["id"] for row in result["items"]] == [second["id"]]
    edited = client.put(f"/api/patients/{third['id']}", json={**PAYLOAD, "name": "另一名患者"})
    assert edited.status_code == 200, edited.text
    assert client.get("/api/patients", params={"keyword": "测试患者1"}).json()["total"] == 0


def test_patient_access_requires_login(config):
    with TestClient(create_app(config), headers=HEADERS) as guest:
        assert guest.get("/api/patients").status_code == 401
        assert guest.post("/api/patients", json=PAYLOAD).status_code == 401


def test_create_list_and_detail_are_persisted(client, config):
    patient = create_patient(client)
    day = datetime.fromtimestamp(patient["created_at"], timezone(timedelta(hours=8))).strftime(
        "%Y%m%d"
    )
    assert patient["id"] == day + "0001"
    assert patient["clinical_notes"] == "测试诊断意见"
    assert patient["last_assessment_at"] is None
    listing = client.get("/api/patients").json()
    assert listing["total"] == 1
    assert listing["items"][0]["id"] == patient["id"]
    with TestClient(create_app(config), headers=HEADERS) as reopened:
        reopened.cookies.update(client.cookies)
        assert reopened.get(f"/api/patients/{patient['id']}").json()["name"] == "测试患者甲"


def test_duplicate_name_requires_confirmation_and_does_not_consume_id(client):
    create_patient(client)
    duplicate = client.post("/api/patients", json={**PAYLOAD, "name": " 测试患者甲 "})
    assert duplicate.status_code == 409
    assert "同名" in duplicate.json()["detail"]
    assert create_patient(client, name="测试患者甲2")["id"].endswith("0002")


@pytest.mark.parametrize(
    "values",
    [
        {"name": "   "},
        {"birth_date": "2999-01-01"},
        {"sex": "invalid"},
        {"onset_date": "1980-01-01"},
        {"onset_date": "2999-01-01"},
        {"name": "名" * 65},
        {"clinical_notes": "a" * 2001},
    ],
)
def test_invalid_patient_values_are_rejected(client, values):
    assert client.post("/api/patients", json={**PAYLOAD, **values}).status_code == 422


def test_pagination_and_literal_name_id_filter(client):
    first = create_patient(client, name="测试_甲%")
    create_patient(client, name="测试患者乙")
    assert client.get("/api/patients", params={"name": "%"}).json()["total"] == 1
    assert client.get("/api/patients", params={"name": "_"}).json()["total"] == 1
    assert client.get("/api/patients", params={"patient_id": first["id"]}).json()["total"] == 1
    page = client.get("/api/patients", params={"page_size": 1, "page": 2}).json()
    assert page["total"] == 2 and len(page["items"]) == 1
    assert client.get("/api/patients", params={"page_size": 101}).status_code == 422


def test_created_date_range_is_inclusive_in_beijing_time(client, config):
    patient = create_patient(client)
    when = int(datetime(2026, 10, 1, 0, 5, tzinfo=timezone(timedelta(hours=8))).timestamp())
    with sqlite3.connect(config.database_path) as db:
        db.execute("UPDATE patients SET created_at = ? WHERE id = ?", (when, patient["id"]))
    params = {"created_from": "2026-10-01", "created_to": "2026-10-01"}
    assert client.get("/api/patients", params=params).json()["total"] == 1
    assert client.get("/api/patients", params={"created_to": "2026-09-30"}).json()["total"] == 0
    assert (
        client.get(
            "/api/patients",
            params={"created_from": "2026-10-02", **params, "created_to": "2026-09-30"},
        ).status_code
        == 422
    )


def test_ids_remain_unique_with_concurrent_creation(client):
    def create(index):
        return create_patient(client, name=f"并发测试{index}")["id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(create, range(8)))
    assert len(set(ids)) == 8
    assert sorted(int(value[-4:]) for value in ids) == list(range(1, 9))


def test_patient_deletion_is_logical_and_ids_are_not_reused(client, config):
    patient = create_patient(client)
    assert client.post("/api/patients/delete", json={"ids": [patient["id"]]}).status_code == 204
    assert client.get("/api/patients").json()["total"] == 0
    assert client.get(f"/api/patients/{patient['id']}").status_code == 404
    assert create_patient(client)["id"].endswith("0002")
    with sqlite3.connect(config.database_path) as db:
        assert db.execute(
            "SELECT deleted_at FROM patients WHERE id = ?", (patient["id"],)
        ).fetchone()[0]


@pytest.fixture
def record(client, config):
    from sqlalchemy.orm import Session

    from eeg_backend.infrastructure.persistence.database import build_engine
    from eeg_backend.infrastructure.persistence.models import Examination

    patient = create_patient(client)
    directory = config.data_dir / "records"
    directory.mkdir()
    (directory / "test.edf").write_bytes(b"isolated test EEG file")
    engine = build_engine(config)
    with Session(engine) as db:
        examination = Examination(
            patient_id=patient["id"],
            device_name="PONY",
            eeg_number="123",
            recorded_at=int(time.time()),
            duration_seconds=60,
            channel_count=32,
            sample_rate=1000,
            filename="test.edf",
            storage_key="test.edf",
            size_bytes=22,
        )
        db.add(examination)
        db.commit()
        result = (patient["id"], examination.id)
    engine.dispose()
    return result


def test_record_list_assessment_filter_and_authenticated_download(client, record):
    patient_id, record_id = record
    records = client.get(f"/api/patients/{patient_id}/records").json()
    assert len(records) == 1 and records[0]["available"]
    assert records[0]["device_name"] == "PONY"
    assert records[0]["eeg_number"] == "123"
    assert records[0]["ended_at"] == records[0]["recorded_at"] + records[0]["duration_seconds"]
    assert records[0]["channel_count"] == 32
    assert records[0]["sample_rate"] == 1000
    assert "storage_key" not in records[0]

    assert client.get(f"/api/patients/{patient_id}").json()["last_assessment_at"] is not None
    assert (
        client.get("/api/patients", params={"assessment_from": "2020-01-01"}).json()["total"] == 1
    )
    url = f"/api/patients/{patient_id}/records/{record_id}/download"
    assert client.head(url).status_code == 200
    response = client.get(url)
    assert response.content == b"isolated test EEG file"
    assert "attachment" in response.headers["content-disposition"]
    client.cookies.clear()
    assert client.get(url).status_code == 401


def test_record_keyword_matches_number_or_patient_with_date_and_pagination(client, config, record):
    from sqlalchemy.orm import Session

    from eeg_backend.infrastructure.persistence.database import build_engine
    from eeg_backend.infrastructure.persistence.models import Examination

    patient_id, record_id = record
    second = create_patient(client, name="检查123患者")
    boundary = int(datetime(2026, 11, 4, tzinfo=timezone(timedelta(hours=8))).timestamp())
    engine = build_engine(config)
    with Session(engine) as db:
        existing = db.get(Examination, record_id)
        existing.recorded_at = boundary
        db.add(
            Examination(
                patient_id=second["id"],
                device_name="PONY",
                eeg_number="ABC_%",
                recorded_at=boundary + 86339,
                duration_seconds=60,
                channel_count=16,
                sample_rate=500,
                filename="other.edf",
                storage_key="other.edf",
                size_bytes=0,
            )
        )
        db.commit()
    engine.dispose()

    params = {
        "keyword": " 123 ",
        "recorded_from": "2026-11-04",
        "recorded_to": "2026-11-04",
        "page_size": 1,
    }
    first = client.get("/api/patients/records", params=params)
    assert first.status_code == 200, first.text
    assert first.json()["total"] == 2
    assert first.json()["items"][0]["patient_id"] == second["id"]
    page_two = client.get("/api/patients/records", params={**params, "page": 2}).json()
    assert page_two["items"][0]["id"] == record_id
    assert (
        client.get("/api/patients/records", params={"keyword": "测试患者甲"}).json()["items"][0][
            "patient_id"
        ]
        == patient_id
    )
    assert client.get("/api/patients/records", params={"keyword": "_%"}).json()["total"] == 1
    assert client.get("/api/patients/records", params={"keyword": "不存在"}).json()["total"] == 0
    assert (
        client.get(
            "/api/patients/records", params={**params, "recorded_to": "2026-11-03"}
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/patients/records", params={"keyword": "123", "recorded_from": "2026-11-05"}
        ).json()["total"]
        == 0
    )


def test_record_date_filter_requires_the_entire_record_in_beijing_range(client, config, record):
    from sqlalchemy.orm import Session

    from eeg_backend.infrastructure.persistence.database import build_engine
    from eeg_backend.infrastructure.persistence.models import Examination

    _, record_id = record
    boundary = int(datetime(2026, 11, 5, tzinfo=timezone(timedelta(hours=8))).timestamp())
    engine = build_engine(config)
    with Session(engine) as db:
        current = db.get(Examination, record_id)
        current.recorded_at = boundary - 60
        current.duration_seconds = 60
        db.commit()
    engine.dispose()

    endpoint = "/api/patients/records"
    filters = {"recorded_from": "2026-11-04", "recorded_to": "2026-11-04"}
    assert client.get(endpoint, params=filters).json()["items"] == []
    extended = client.get(endpoint, params={**filters, "recorded_to": "2026-11-05"})
    assert extended.json()["total"] == 1
    assert client.get(endpoint, params={"recorded_from": "2026-11-05"}).json()["total"] == 0


def test_record_end_only_uses_recorded_at_index_range(client, record):
    from sqlalchemy import event

    engine = client.app.state.engine
    queries = []

    def capture(_conn, _cursor, sql, params, _context, _executemany):
        if sql.startswith("SELECT") and "examinations.duration_seconds <" in sql:
            queries.append((sql, params))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = client.get("/api/patients/records", params={"recorded_to": "2099-01-01"})
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert response.status_code == 200 and response.json()["total"] == 1
    assert len(queries) == 2
    with engine.connect() as connection:
        for sql, params in queries:
            plan = connection.exec_driver_sql("EXPLAIN QUERY PLAN " + sql, params)
            assert any("recorded_at<?" in row[3] for row in plan), (sql, params)


def test_record_list_uses_the_patient_display_name(client, record):
    patient_id, record_id = record
    patient = client.get(f"/api/patients/{patient_id}").json()
    created = client.post(
        "/api/patients?confirm_duplicate=true", json={**PAYLOAD, "name": patient["name"]},
    )
    assert created.status_code == 201, created.text
    display_name = client.get(f"/api/patients/{patient_id}").json()["display_name"]
    assert display_name != patient["name"]
    listed = client.get("/api/patients/records").json()["items"]
    assert next(item for item in listed if item["id"] == record_id)["patient_name"] == display_name


def test_record_cannot_be_downloaded_for_another_patient(client, record):
    _, record_id = record
    another = create_patient(client, name="另一个患者")
    assert (
        client.get(f"/api/patients/{another['id']}/records/{record_id}/download").status_code == 404
    )


def test_deleted_record_is_hidden_and_no_longer_downloadable(client, record, config):
    patient_id, record_id = record
    url = f"/api/patients/{patient_id}/records/{record_id}"
    assert client.delete(url).status_code == 204
    assert client.get(f"/api/patients/{patient_id}/records").json() == []
    assert client.get(url + "/download").status_code == 404
    assert client.get(f"/api/patients/{patient_id}").json()["last_assessment_at"] is None
    assert (config.data_dir / "records/test.edf").exists()


@pytest.mark.parametrize("key", ["../app.sqlite3", "/etc/passwd"])
def test_record_storage_path_cannot_escape_record_directory(client, record, config, key):
    patient_id, record_id = record
    with sqlite3.connect(config.database_path) as db:
        db.execute("UPDATE examinations SET storage_key = ? WHERE id = ?", (key, record_id))
    assert client.get(f"/api/patients/{patient_id}/records/{record_id}/download").status_code == 404
    assert not client.get(f"/api/patients/{patient_id}/records").json()[0]["available"]


def test_deleted_patient_records_cannot_be_accessed(client, record):
    patient_id, record_id = record
    client.post("/api/patients/delete", json={"ids": [patient_id]})
    assert client.get(f"/api/patients/{patient_id}/records").status_code == 404
    assert client.get(f"/api/patients/{patient_id}/records/{record_id}/download").status_code == 404


def test_same_name_requires_confirmation_and_preserves_identity(client):
    first = create_patient(client)
    second = client.post("/api/patients", json=PAYLOAD)
    assert second.status_code == 409
    assert "同名" in second.json()["detail"]
    confirmed = client.post("/api/patients?confirm_duplicate=true", json=PAYLOAD)
    assert confirmed.status_code == 201
    assert confirmed.json()["name"] == first["name"]
    assert confirmed.json()["id"] != first["id"]


def test_patient_create_request_key_is_idempotent(client):
    key = "a14e04b6-f32e-4d5f-882b-8c3018001d01"
    first = client.post(
        "/api/patients", json=PAYLOAD, headers={**HEADERS, "X-Idempotency-Key": key}
    )
    again = client.post(
        "/api/patients", json=PAYLOAD, headers={**HEADERS, "X-Idempotency-Key": key}
    )
    assert first.status_code == 201 and again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    conflict = client.post(
        "/api/patients",
        json={**PAYLOAD, "name": "另一患者"},
        headers={**HEADERS, "X-Idempotency-Key": key},
    )
    assert conflict.status_code == 409
    assert client.get("/api/patients").json()["total"] == 1


def test_concurrent_patient_retry_with_same_key_creates_only_one(client):
    key = "e8d7fe8d-a88c-48bf-86fc-c66295195cea"

    def submit(_):
        return client.post(
            "/api/patients", json=PAYLOAD, headers={**HEADERS, "X-Idempotency-Key": key}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(submit, range(2)))
    assert [r.status_code for r in replies] == [201, 201]
    assert replies[0].json()["id"] == replies[1].json()["id"]
    assert client.get("/api/patients").json()["total"] == 1


def test_record_detail_includes_real_path_without_exposing_it_in_list(client, record, config):
    patient_id, record_id = record
    response = client.get(f"/api/patients/{patient_id}/records/{record_id}")
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["file_path"] == str((config.data_dir / "records" / "test.edf").resolve())
    assert detail["ended_at"] == detail["recorded_at"] + detail["duration_seconds"]
    assert detail["patient_name"] == PAYLOAD["name"]
    assert "file_path" not in client.get("/api/patients/records").json()["items"][0]
    (config.data_dir / "records" / "test.edf").unlink()
    missing = client.get(f"/api/patients/{patient_id}/records/{record_id}").json()
    assert missing["available"] is False
    assert missing["file_path"] == detail["file_path"]


@pytest.mark.parametrize(
    ("snapshot", "expected"),
    [
        ({"serial_number": "AB_EEG_9F817360", "name": "AB-32 EEG"}, "AB_EEG_9F817360"),
        ({"serial_number": None, "name": "采集盒甲"}, "采集盒甲"),
        ({}, "PONY"),
    ],
)
def test_record_detail_uses_captured_device_identity(client, record, config, snapshot, expected):
    import json

    patient_id, record_id = record
    device = client.post("/api/devices", headers=HEADERS, json={
        "name": "当前另一台设备", "device_type": "Pony",
        "channel_count": 32, "default_sample_rate": 500,
    })
    assert device.status_code == 201, device.text
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "UPDATE examinations SET device_id = ?, device_snapshot = ? WHERE id = ?",
            (device.json()["id"], json.dumps(snapshot), record_id),
        )
    response = client.get(f"/api/patients/{patient_id}/records/{record_id}")
    assert response.status_code == 200, response.text
    assert response.json()["device_name"] == expected
    with sqlite3.connect(config.database_path) as db:
        assert db.execute(
            "SELECT device_name FROM examinations WHERE id = ?", (record_id,)
        ).fetchone()[0] == "PONY"


def test_record_detail_does_not_expose_unsafe_path(client, record, config):
    patient_id, record_id = record
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "UPDATE examinations SET storage_key = ? WHERE id = ?", ("../outside", record_id)
        )
    response = client.get(f"/api/patients/{patient_id}/records/{record_id}")
    assert response.status_code == 200
    assert response.json()["file_path"] is None
    assert response.json()["available"] is False


def test_display_names_are_persisted_global_and_recomputed_after_edit_delete(client, config):
    first = create_patient(client, name="张三")
    assert first["display_name"] == "张三"
    second_response = client.post(
        "/api/patients?confirm_duplicate=true", json={**PAYLOAD, "name": "张三"}
    )
    assert second_response.status_code == 201
    second = second_response.json()
    assert second["name"] == "张三" and second["display_name"] == "张三2"
    page = client.get("/api/patients", params={"patient_id": first["id"], "page_size": 1}).json()
    assert page["items"][0]["display_name"] == "张三1"
    with sqlite3.connect(config.database_path) as db:
        assert db.execute(
            "SELECT name, display_name FROM patients WHERE id=?", (first["id"],)
        ).fetchone() == ("", "")
    edited = client.put(
        f"/api/patients/{second['id']}", json={**PAYLOAD, "name": "李四", "sex": "female"}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["display_name"] == "李四"
    assert edited.json()["sex"] == "female"
    assert edited.json()["id"] == second["id"]
    assert client.get(f"/api/patients/{first['id']}").json()["display_name"] == "张三"
    assert (
        client.put(f"/api/patients/{second['id']}", json={**PAYLOAD, "name": "张三"}).status_code
        == 200
    )
    assert client.get(f"/api/patients/{first['id']}").json()["display_name"] == "张三1"
    assert client.post("/api/patients/delete", json={"ids": [first["id"]]}).status_code == 204
    assert client.get(f"/api/patients/{second['id']}").json()["display_name"] == "张三"
    assert client.put(f"/api/patients/{first['id']}", json=PAYLOAD).status_code == 404


@pytest.mark.parametrize(
    "values",
    [
        {"disease_type": ""},
        {"disease_type": "  "},
        {"onset_date": None},
        {"sex": "unknown"},
        {"disease_type": "病" * 21},
        {"clinical_notes": "诊" * 151},
    ],
)
def test_new_and_edit_validation_enforces_required_fields_and_separate_limits(client, values):
    patient = create_patient(client)
    assert client.post("/api/patients", json={**PAYLOAD, **values}).status_code == 422
    assert (
        client.put(f"/api/patients/{patient['id']}", json={**PAYLOAD, **values}).status_code == 422
    )
    assert client.get(f"/api/patients/{patient['id']}").json()["name"] == PAYLOAD["name"]


def test_edit_accepts_exact_character_limits_and_optional_notes(client):
    patient = create_patient(client, disease_type="病" * 20, clinical_notes="诊" * 150)
    result = client.put(f"/api/patients/{patient['id']}", json={**PAYLOAD, "clinical_notes": ""})
    assert result.status_code == 200
    assert result.json()["clinical_notes"] == ""


def test_next_id_preview_does_not_consume_number(client):
    preview = client.get("/api/patients/next-id")
    assert preview.status_code == 200
    assert client.get("/api/patients/next-id").json() == preview.json()
    patient = create_patient(client)
    assert patient["id"] == preview.json()["id"]
    assert client.get("/api/patients/next-id").json()["id"].endswith("0002")


@pytest.mark.parametrize("has_display_name", [False, True])
def test_display_name_migration_backfills_legacy_duplicates_without_losing_records(
    tmp_path, has_display_name
):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, revision="0016_local_settings")
    with sqlite3.connect(settings.database_path) as db:
        if not has_display_name:
            columns = {row[1] for row in db.execute("PRAGMA table_info(patients)")}
            if "display_name" in columns:
                db.execute("ALTER TABLE patients DROP COLUMN display_name")
        for index, deleted in [(1, None), (2, None), (3, 123)]:
            db.execute(
                "INSERT INTO patients(id, patient_uid, patient_code, name, birth_date, sex, "
                "disease_type, onset_date, clinical_notes, created_at, deleted_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    str(index),
                    f"uid{index}",
                    f"code{index}",
                    "旧患者",
                    "1990-01-01",
                    "unknown",
                    "",
                    None,
                    "保留旧意见" * 40,
                    index,
                    deleted,
                ),
            )
    initialize_database(settings)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT name, display_name FROM patients ORDER BY id").fetchall() == [
            ("", ""), ("", ""), ("", ""),
        ]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from eeg_backend.application.patients import list_patients
    from eeg_backend.domain.patients import PatientFilters
    from eeg_backend.infrastructure.persistence.database import build_engine
    from eeg_backend.infrastructure.persistence.models import Patient

    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            result = list_patients(db, PatientFilters(keyword="旧患者1"))
            assert [row.id for row in result.items] == ["1"]
            patients = list(db.scalars(select(Patient).order_by(Patient.id)))
            assert [(row.name, row.display_name) for row in patients] == [
                ("旧患者", "旧患者1"), ("旧患者", "旧患者2"), ("旧患者", "旧患者"),
            ]
            assert patients[0].clinical_notes == "保留旧意见" * 40
    finally:
        engine.dispose()
