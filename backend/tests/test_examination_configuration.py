import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from eeg_backend.application.auth import create_user
from eeg_backend.domain.patients import PatientError
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
DEVICE = {
    "name": "设备甲",
    "device_type": "Pony",
    "serial_number": None,
    "ip_address": "127.0.0.1",
    "channel_count": 32,
    "default_sample_rate": 500,
    "disabled": False,
}


@pytest.fixture
def config(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config)
    create_user(config, "demo", "Demo123456")
    return config


@pytest.fixture
def client(config):
    with TestClient(create_app(config), headers=HEADERS) as client:
        assert (
            client.post(
                "/api/auth/login", json={"username": "demo", "password": "Demo123456"}
            ).status_code
            == 200
        )
        yield client


def test_configuration_crud_persists(client, config):
    d = client.post(
        "/api/devices",
        json={**DEVICE, "name": "  设备甲  ", "serial_number": "  ", "ip_address": "  "},
    )
    assert d.status_code == 201, d.text
    assert d.json()["name"] == "设备甲"
    assert d.json()["serial_number"] is None
    assert d.json()["ip_address"] is None
    assert d.json()["connection_supported"] is False
    assert d.json()["connection_status"] == "not_connected"
    with TestClient(create_app(config), headers=HEADERS) as reopened:
        reopened.cookies.update(client.cookies)
        assert reopened.get("/api/devices").json()[0]["id"] == d.json()["id"]
    d2 = client.put(f"/api/devices/{d.json()['id']}", json={**DEVICE, "disabled": True})
    assert d2.status_code == 200
    assert d2.json()["disabled_at"] is not None
    assert client.get("/api/devices").json() == []
    assert len(client.get("/api/devices?include_disabled=true").json()) == 1


@pytest.mark.parametrize(
    "path,payload",
    [
        ("devices", {**DEVICE, "name": " "}),
        ("devices", {**DEVICE, "name": "名" * 129}),
        ("devices", {**DEVICE, "ip_address": "bad-ip"}),
        ("devices", {**DEVICE, "channel_count": True}),
        ("devices", {**DEVICE, "created_at": 1}),
        ("devices", {**DEVICE, "default_sample_rate": 0}),
    ],
)
def test_invalid_configuration(client, path, payload):
    assert client.post(f"/api/{path}", json=payload).status_code == 422


def test_configuration_permissions(client, config):
    with TestClient(create_app(config), headers=HEADERS) as guest:
        for path in ("devices",):
            assert guest.get(f"/api/{path}").status_code == 401
    assert (
        client.post(
            "/api/devices", json=DEVICE, headers={"Origin": "https://untrusted.example"}
        ).status_code
        == 403
    )
    assert client.put("/api/devices/999", json=DEVICE).status_code == 404
    for _ in range(2):
        r = client.post("/api/devices", json={**DEVICE, "serial_number": "unique"})
    assert r.status_code == 409
    v6 = client.post("/api/devices", json={**DEVICE, "ip_address": "2001:0db8::1"})
    assert v6.status_code == 201
    assert v6.json()["ip_address"] == "2001:db8::1"


def make_patient(client, name="检查关联患者"):
    response = client.post(
        "/api/patients",
        json={
            "name": name,
            "birth_date": "1990-01-01",
            "sex": "male",
            "disease_type": "测试疾病",
            "onset_date": "2020-01-01",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_configuration_is_frozen_before_master_update(client, config):
    from sqlalchemy.orm import Session

    from eeg_backend.application import examination_configuration as service
    from eeg_backend.domain.examination_configuration import ExaminationIndexInput

    patient = make_patient(client)
    device = client.post("/api/devices", json=DEVICE).json()["id"]
    engine = build_engine(config)
    with Session(engine) as db:
        frozen = service.freeze_configuration(db, patient, device, 16, 250)
    with pytest.raises(ValidationError):
        frozen.device_snapshot.name = "篡改"
    client.put(
        f"/api/devices/{device}",
        json={**DEVICE, "name": "新设备名称", "ip_address": "10.1.1.2", "disabled": True},
    )
    with Session(engine) as db:
        record = service.create_configured_examination(
            db,
            frozen,
            ExaminationIndexInput(
                eeg_number="CONFIG-1",
                recorded_at=100,
                duration_seconds=90,
                filename="a.edf",
                storage_key="a.edf",
                size_bytes=100,
            ),
        )
        record_id = record.id
    response = client.get(f"/api/patients/{patient}/records/{record_id}/configuration")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["device_id"] == device
    assert data["device_snapshot"]["name"] == "设备甲"
    assert data["device_snapshot"]["ip_address"] == "127.0.0.1"
    assert data["device_snapshot"]["actual_channel_count"] == 16
    assert data["device_snapshot"]["actual_sample_rate"] == 250
    for snapshot in ("device_snapshot",):
        assert data[snapshot]["schema_version"] == 1
    rows = client.get(f"/api/patients/{patient}/records").json()
    assert rows[0]["channel_count"] == 16 and rows[0]["sample_rate"] == 250
    other = make_patient(client, "其他患者")
    assert client.get(f"/api/patients/{other}/records/{record_id}/configuration").status_code == 404
    with Session(engine) as db:
        with pytest.raises(PatientError, match="停用"):
            service.freeze_configuration(db, patient, device, 16, 250)
    engine.dispose()


def test_new_binding_validation_and_legacy_read(client, config):
    from sqlalchemy.orm import Session

    from eeg_backend.application import examination_configuration as service
    from eeg_backend.domain.examination_configuration import ExaminationIndexInput
    from eeg_backend.infrastructure.persistence.models import Examination

    patient = make_patient(client)
    device = client.post("/api/devices", json=DEVICE).json()["id"]
    engine = build_engine(config)
    values = ExaminationIndexInput(
        eeg_number="BIND-1",
        recorded_at=100,
        duration_seconds=90,
        filename="a.edf",
        storage_key="a.edf",
        size_bytes=100,
    )
    with Session(engine) as db:
        frozen = service.freeze_configuration(db, patient, device, 32, 500)
        record_id = service.create_configured_examination(db, frozen, values).id
        with pytest.raises(PatientError, match="脑电图号"):
            service.create_configured_examination(db, frozen, values)
        assert len(client.get(f"/api/patients/{patient}/records").json()) == 1
        old = Examination(
            patient_id=patient,
            device_name="历史设备",
            eeg_number="LEGACY-1",
            recorded_at=1,
            duration_seconds=10,
            channel_count=8,
            sample_rate=100,
            filename="old.edf",
            storage_key="old.edf",
            size_bytes=10,
        )
        db.add(old)
        db.commit()
        old_id = old.id
    old = client.get(f"/api/patients/{patient}/records/{old_id}/configuration").json()
    assert old["device_snapshot"] is None
    assert old["legacy_device_name"] == "历史设备"
    assert old["channel_count"] == 8 and old["sample_rate"] == 100
    with Session(engine) as db:
        with pytest.raises(ValidationError):
            service.freeze_configuration(db, patient, device, 0, 500)
        with pytest.raises(PatientError, match="不存在"):
            service.freeze_configuration(db, patient, 999, 32, 500)
    assert client.delete(f"/api/patients/{patient}/records/{record_id}").status_code == 204
    assert (
        client.get(f"/api/patients/{patient}/records/{record_id}/configuration").status_code == 404
    )
    client.post("/api/patients/delete", json={"ids": [patient]})
    assert client.get(f"/api/patients/{patient}/records/{old_id}/configuration").status_code == 404
    engine.dispose()


def test_freeze_rechecks_master_after_another_session_disabled_it(client, config):
    from sqlalchemy.orm import Session

    from eeg_backend.application.examination_configuration import freeze_configuration
    from eeg_backend.infrastructure.persistence.models import Device

    patient = make_patient(client)
    device = client.post("/api/devices", json=DEVICE).json()["id"]
    engine = build_engine(config)
    with Session(engine) as db:
        cached = db.get(Device, device)
        assert cached.disabled_at is None
        assert (
            client.put(f"/api/devices/{device}", json={**DEVICE, "disabled": True}).status_code
            == 200
        )
        with pytest.raises(PatientError, match="停用"):
            freeze_configuration(db, patient, device, 32, 500)
    engine.dispose()


@pytest.mark.parametrize("field", ["channel_count", "default_sample_rate"])
def test_device_integer_outside_database_range_is_rejected(client, field):
    response = client.post("/api/devices", json={**DEVICE, field: 9223372036854775808})
    assert response.status_code == 422


def test_work_scheme_api_removed(client):
    assert client.get("/api/work-schemes").status_code == 404


def test_prepare_uses_paired_ab32_by_default():
    from eeg_backend.domain.acquisition import PrepareSessionInput

    request = PrepareSessionInput(
        patient_id="202610230001", request_key="00000000-0000-0000-0000-000000000001",
        channel_count=16, sample_rate_hz=250, gain=12, reference="ears",
    )
    assert request.device_id is None
    assert request.source_type == "ab32_test"
    assert "work_scheme_id" not in request.model_dump()
