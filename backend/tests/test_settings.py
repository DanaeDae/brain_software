import sqlite3
import time
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from eeg_backend.application.auth import create_user
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
VALUES = {"institution_name": "测试医院", "department_name": "神经内科"}


@pytest.fixture
def config(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config)
    initialize_accounts(config)
    with TestClient(create_app(config), headers=HEADERS) as admin:
        admin.post("/api/auth/login", json={"username": "admin", "password": "admin"})
        changed = admin.post(
            "/api/auth/change-password",
            json={"current_password": "admin", "new_password": "Admin123456"},
        )
        assert changed.status_code == 204
    create_user(config, "demo", "Demo123456")
    return config


@pytest.fixture
def client(config):
    with TestClient(create_app(config), headers=HEADERS) as instance:
        assert (
            instance.post(
                "/api/auth/login",
                json={
                    "username": "admin",
                    "password": "Admin123456",
                },
            ).status_code
            == 200
        )
        yield instance


def test_settings_require_authentication(config):
    with TestClient(create_app(config), headers=HEADERS) as guest:
        assert guest.get("/api/settings/institution").status_code == 401
        assert guest.put("/api/settings/institution", json=VALUES).status_code == 401
        assert guest.get("/api/system/info").status_code == 401
        assert guest.get("/api/system/controls/disk").status_code == 401


def test_doctor_can_read_but_cannot_change_institution(client, config):
    saved = client.put("/api/settings/institution", json=VALUES)
    assert saved.status_code == 200
    with TestClient(create_app(config), headers=HEADERS) as doctor:
        login = doctor.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
        assert login.status_code == 200
        assert doctor.get("/api/settings/institution").json() == saved.json()
        denied = doctor.put(
            "/api/settings/institution",
            json={"institution_name": "不允许修改", "department_name": "其他科室"},
        )
        assert denied.status_code == 403
        assert doctor.get("/api/settings/institution").json() == saved.json()
    assert client.get("/api/settings/institution").json() == saved.json()


def test_disk_information_uses_configured_data_directory(client, config, monkeypatch):
    import shutil

    seen = []

    def usage(path):
        seen.append(path)
        return shutil._ntuple_diskusage(1000, 600, 400)

    monkeypatch.setattr("eeg_backend.api.system_controls.shutil.disk_usage", usage)
    response = client.get("/api/system/controls/disk")
    assert response.status_code == 200
    assert response.json() == {"total_bytes": 1000, "used_bytes": 600, "available_bytes": 400}
    assert seen == [config.data_dir]


def test_disk_information_handles_unavailable_storage(client, monkeypatch):
    def unavailable(_path):
        raise OSError("unavailable")

    monkeypatch.setattr("eeg_backend.api.system_controls.shutil.disk_usage", unavailable)
    assert client.get("/api/system/controls/disk").status_code == 503


def test_institution_saves_trimmed_fields_and_server_metadata(client, config):
    empty = client.get("/api/settings/institution")
    assert empty.status_code == 200
    assert empty.json() == {
        "institution_name": "",
        "department_name": "",
        "updated_at": None,
        "updated_by": None,
    }
    before = int(time.time())
    saved = client.put(
        "/api/settings/institution",
        json={
            "institution_name": "  测试医院  ",
            "department_name": " 神经内科 ",
        },
    )
    assert saved.status_code == 200
    assert saved.json() | VALUES == saved.json()
    assert saved.json()["updated_by"] == 1
    assert before <= saved.json()["updated_at"] <= int(time.time())
    with TestClient(create_app(config), headers=HEADERS) as reopened:
        reopened.cookies.update(client.cookies)
        assert reopened.get("/api/settings/institution").json() == saved.json()
    assert (
        client.put(
            "/api/settings/institution",
            json={
                "institution_name": " " + "名" * 128 + " ",
                "department_name": "   ",
            },
        ).json()["department_name"]
        == ""
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"institution_name": "名" * 129},
        {"department_name": "科" * 129},
        {"institution_name": 123},
        {"department_name": None},
        {"updated_by": 999},
        {"updated_at": 1},
        {"volume": 50},
    ],
)
def test_invalid_institution_write_does_not_change_previous_value(client, overrides):
    assert client.put("/api/settings/institution", json=VALUES).status_code == 200
    assert client.put("/api/settings/institution", json=VALUES | overrides).status_code == 422
    assert client.get("/api/settings/institution").json()["institution_name"] == "测试医院"


def test_institution_origin_is_checked(client):
    assert (
        client.put(
            "/api/settings/institution",
            json=VALUES,
            headers={"Origin": "https://untrusted.invalid"},
        ).status_code
        == 403
    )


def test_failed_transaction_rolls_back_both_fields(client, config):
    previous = client.put("/api/settings/institution", json=VALUES).json()
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "CREATE TRIGGER reject_institution BEFORE UPDATE ON institution_profile "
            "BEGIN SELECT RAISE(ABORT, 'test failure'); END"
        )
    response = client.put(
        "/api/settings/institution",
        json={
            "institution_name": "不能保存",
            "department_name": "也不能保存",
        },
    )
    assert response.status_code == 500
    assert response.json()["code"] == "database_error"
    assert "test failure" not in response.text
    assert client.get("/api/settings/institution").json() == previous


def test_system_info_failure_does_not_break_institution_or_auth(client, monkeypatch):
    from eeg_backend.api import settings
    from eeg_backend.runtime.release import ReleaseInfoError

    info = client.get("/api/system/info")
    assert info.status_code == 200

    def broken():
        raise ReleaseInfoError("bad resource")

    monkeypatch.setattr(settings, "read_release_info", broken)
    assert client.get("/api/system/info").status_code == 503
    assert client.get("/api/auth/me").status_code == 200
    assert client.put("/api/settings/institution", json=VALUES).status_code == 200


def test_upgrade_preserves_existing_data_and_singleton_constraint(tmp_path):
    config = Settings(data_dir=tmp_path)
    migration = Config()
    from eeg_backend.infrastructure.persistence import database

    migration.set_main_option(
        "script_location", str(Path(database.__file__).with_name("migrations"))
    )
    engine = build_engine(config)
    with engine.begin() as connection:
        migration.attributes["connection"] = connection
        command.upgrade(migration, "0004_examination_identity")
    with sqlite3.connect(config.database_path) as db:
        from eeg_backend.application.auth import PASSWORD_HASH

        db.execute(
            "INSERT INTO users (username, password_hash, is_active, failed_attempts, locked_until) "
            "VALUES (?, ?, 1, 0, 0)",
            ("demo", PASSWORD_HASH.hash("Demo123456")),
        )
        db.execute(
            "INSERT INTO patients VALUES ('202610160001','迁移患者','1990-01-01',"
            "'male','','','',1,NULL)"
        )
        db.execute("INSERT INTO patient_sequences VALUES ('20261016', 2)")
        db.execute(
            "INSERT INTO examinations (id, patient_id, device_name, eeg_number, recorded_at, "
            "duration_seconds, channel_count, sample_rate, filename, storage_key, size_bytes, "
            "deleted_at) "
            "VALUES (1,'202610160001','PONY','MIG-001',1,2,3,4,'file','storage',5,NULL)"
        )
        tables = ["users", "patients", "examinations", "patient_sequences"]
        columns = {
            table: ",".join(row[1] for row in db.execute(f"PRAGMA table_info({table})"))
            for table in tables
        }
        previous = {
            table: db.execute(f"SELECT {columns[table]} FROM {table}").fetchall()
            for table in tables
        }
    initialize_database(config)
    initialize_database(config)
    with sqlite3.connect(config.database_path) as db:
        for table, rows in previous.items():
            if table == "patients":
                continue  # Private fields are now encrypted; verify their public values below.
            assert db.execute(f"SELECT {columns[table]} FROM {table}").fetchall() == rows
        assert db.execute("SELECT * FROM institution_profile").fetchall() == [
            (1, "", "", None, None)
        ]
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO institution_profile (id) VALUES (2)")
    from datetime import date

    from sqlalchemy.orm import Session

    from eeg_backend.infrastructure.persistence.models import Patient

    with Session(engine) as db:
        patient = db.get(Patient, "202610160001")
        assert patient.name == patient.display_name == "迁移患者"
        assert patient.birth_date == date(1990, 1, 1)
        assert patient.sex == "male"
        assert patient.disease_type == patient.clinical_notes == ""
        assert patient.onset_date is None
        assert patient.created_at == 1 and patient.deleted_at is None
    engine.dispose()


def test_last_save_writes_both_fields_even_when_another_session_changed_them(config):
    from sqlalchemy.orm import Session

    from eeg_backend.application.settings import save_institution
    from eeg_backend.domain.settings import InstitutionInput
    from eeg_backend.infrastructure.persistence.models import InstitutionProfile

    engine = build_engine(config)
    try:
        with Session(engine) as first, Session(engine) as second:
            stale = second.get(InstitutionProfile, 1)
            assert stale.institution_name == ""
            save_institution(first, InstitutionInput(**VALUES), 1)
            # The second save deliberately clears the institution, which was empty
            # when its session first read it. It must overwrite the first writer.
            save_institution(
                second,
                InstitutionInput(
                    institution_name="",
                    department_name="最后保存科室",
                ),
                1,
            )
        with sqlite3.connect(config.database_path) as db:
            assert db.execute(
                "SELECT institution_name, department_name FROM institution_profile"
            ).fetchone() == ("", "最后保存科室")
    finally:
        engine.dispose()
