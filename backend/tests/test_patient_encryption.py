import base64
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from eeg_backend.application.auth import create_user
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
PATIENT = {
    "name": "患者张三Alpha",
    "birth_date": "1981-04-07",
    "sex": "female",
    "disease_type": "受保护疾病",
    "onset_date": "2020-05-06",
    "clinical_notes": "这是一段只应保存在密文中的临床意见",
}


def test_field_frame_authenticates_data_context_key_and_tag():
    from eeg_backend.infrastructure.security.fields import FieldCipher, FieldEncryptionError

    key_id = str(uuid4())
    cipher = FieldCipher(key_id, bytes(range(16)))
    context = b"patient:one:uid-one:v1"
    encoded = cipher.encrypt(PATIENT, context)
    assert PATIENT["name"] not in encoded
    assert cipher.decrypt(encoded, context) == PATIENT
    assert cipher.encrypt(PATIENT, context) != encoded
    with pytest.raises(FieldEncryptionError):
        cipher.decrypt(encoded, b"patient:two:uid-two:v1")
    with pytest.raises(FieldEncryptionError):
        FieldCipher(key_id, bytes(reversed(range(16)))).decrypt(encoded, context)
    with pytest.raises(FieldEncryptionError):
        FieldCipher(str(uuid4()), bytes(range(16))).decrypt(encoded, context)
    parts = encoded.split("$")
    sealed = bytearray(base64.b64decode(parts[-1], validate=True))
    sealed[-1] ^= 1
    parts[-1] = base64.b64encode(sealed).decode()
    with pytest.raises(FieldEncryptionError):
        cipher.decrypt("$".join(parts), context)
    for invalid in ["", "plain text", encoded[:-3]]:
        with pytest.raises(FieldEncryptionError):
            cipher.decrypt(invalid, context)


@pytest.fixture
def config(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    initialize_database(settings)
    create_user(settings, "demo", "Demo123456")
    return settings


@pytest.fixture
def client(config):
    from eeg_backend.main import create_app

    with TestClient(create_app(config), headers=HEADERS) as client:
        assert (
            client.post(
                "/api/auth/login", json={"username": "demo", "password": "Demo123456"}
            ).status_code
            == 200
        )
        yield client


def test_patient_fields_are_encrypted_while_search_and_duplicate_names_still_work(client, config):
    response = client.post("/api/patients", json=PATIENT)
    assert response.status_code == 201, response.text
    first = response.json()
    for field, value in PATIENT.items():
        assert first[field] == value
    with sqlite3.connect(config.database_path) as db:
        row = db.execute("SELECT * FROM patients WHERE id=?", (first["id"],)).fetchone()
        raw = repr(row)
        assert PATIENT["name"] not in raw
        assert PATIENT["clinical_notes"] not in raw
        assert PATIENT["birth_date"] not in raw
        assert PATIENT["disease_type"] not in raw
        assert PATIENT["onset_date"] not in raw
    assert PATIENT["clinical_notes"].encode() not in config.database_path.read_bytes()
    for query in ["张三", "ALPHA", "三Al", "患", "ha"]:
        page = client.get("/api/patients", params={"keyword": query}).json()
        assert [row["id"] for row in page["items"]] == [first["id"]]
    duplicate = client.post("/api/patients", json=PATIENT)
    assert duplicate.status_code == 409
    second = client.post("/api/patients?confirm_duplicate=true", json=PATIENT).json()
    assert second["display_name"] == PATIENT["name"] + "2"
    assert (
        client.get(f"/api/patients/{first['id']}").json()["display_name"] == PATIENT["name"] + "1"
    )
    changed = client.put(f"/api/patients/{second['id']}", json=PATIENT | {"name": "另一名患者"})
    assert changed.status_code == 200
    assert client.get(f"/api/patients/{first['id']}").json()["display_name"] == PATIENT["name"]
    assert client.get("/api/patients", params={"keyword": "另一名"}).json()["total"] == 1
    assert client.get("/api/patients", params={"keyword": "张三"}).json()["total"] == 1


def test_ciphertext_copied_to_another_patient_is_rejected(client, config):
    first = client.post("/api/patients", json=PATIENT).json()
    second = client.post("/api/patients", json=PATIENT | {"name": "另一患者"}).json()
    with sqlite3.connect(config.database_path) as db:
        sealed = db.execute(
            "SELECT private_data FROM patients WHERE id=?", (first["id"],)
        ).fetchone()[0]
        db.execute("UPDATE patients SET private_data=? WHERE id=?", (sealed, second["id"]))
    response = client.get(f"/api/patients/{second['id']}")
    assert response.status_code == 503
    assert PATIENT["name"] not in response.text


def test_missing_key_fails_closed_without_generating_replacement(client, config):
    from eeg_backend.infrastructure.security.keys import KeyStore

    created = client.post("/api/patients", json=PATIENT).json()
    with sqlite3.connect(config.database_path) as db:
        key_id = db.execute("SELECT key_id FROM patient_encryption_state WHERE id=1").fetchone()[0]
    path = KeyStore(config).path_for(key_id)
    saved = path.read_bytes()
    path.unlink()
    engine = build_engine(config)
    try:
        from eeg_backend.infrastructure.persistence.models import Patient
        from eeg_backend.infrastructure.security.fields import FieldEncryptionError

        with Session(engine) as db, pytest.raises(FieldEncryptionError):
            patient = db.get(Patient, created["id"])
            _ = patient.name
        assert not path.exists()
        with pytest.raises(FieldEncryptionError):
            initialize_database(config)
        assert not path.exists()
    finally:
        path.write_bytes(saved)
        path.chmod(0o600)
        engine.dispose()


def test_legacy_patient_migration_preserves_values_without_plaintext_columns(tmp_path):
    config = Settings(data_dir=tmp_path / "legacy")
    initialize_database(config, revision="0017_patient_display_names")
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "INSERT INTO patients(id,patient_uid,patient_code,name,display_name,birth_date,sex,"
            "disease_type,onset_date,clinical_notes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                "legacy-id",
                "legacy-uid",
                "legacy-code",
                PATIENT["name"],
                PATIENT["name"],
                PATIENT["birth_date"],
                PATIENT["sex"],
                PATIENT["disease_type"],
                PATIENT["onset_date"],
                PATIENT["clinical_notes"],
                1,
            ),
        )
    initialize_database(config)
    initialize_database(config)
    engine = build_engine(config)
    try:
        from eeg_backend.infrastructure.persistence.models import Patient

        with Session(engine) as db:
            patient = db.get(Patient, "legacy-id")
            assert patient.name == PATIENT["name"]
            assert patient.birth_date.isoformat() == PATIENT["birth_date"]
            assert patient.clinical_notes == PATIENT["clinical_notes"]
        with sqlite3.connect(config.database_path) as db:
            assert db.execute(
                "SELECT name,display_name,disease_type,clinical_notes FROM patients"
            ).fetchone() == ("", "", "", "")
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        engine.dispose()


def test_failed_key_creation_rolls_back_schema_and_can_be_retried(tmp_path, monkeypatch):
    from eeg_backend.infrastructure.security.keys import KeyStore, KeyStoreError

    config = Settings(data_dir=tmp_path / "legacy")
    initialize_database(config, revision="0017_patient_display_names")
    with monkeypatch.context() as patch:

        def unavailable(self, key_id):
            raise KeyStoreError("test DPAPI unavailable")

        patch.setattr(KeyStore, "create", unavailable)
        with pytest.raises(KeyStoreError):
            initialize_database(config)
    with sqlite3.connect(config.database_path) as db:
        assert (
            db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='patient_encryption_state'"
            ).fetchone()
            is None
        )
        assert (
            db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "0017_patient_display_names"
        )
    initialize_database(config)


def test_migration_removes_historical_plaintext_in_current_database_freelist(tmp_path):
    config = Settings(data_dir=tmp_path / "legacy")
    initialize_database(config, revision="0017_patient_display_names")
    marker = "historic-plaintext-marker-should-be-removed-" * 150
    with sqlite3.connect(config.database_path) as db:
        db.execute("PRAGMA secure_delete=OFF")
        db.execute(
            "INSERT INTO patients(id,patient_uid,patient_code,name,birth_date,sex,clinical_notes,"
            "created_at,disease_type) VALUES ('deleted','uid-deleted','code-deleted',"
            "'旧患者','1990-01-01',"
            "'unknown',?,1,'')",
            (marker,),
        )
        db.commit()
        db.execute("DELETE FROM patients WHERE id='deleted'")
    assert b"historic-plaintext-marker-should-be-removed-" in config.database_path.read_bytes()
    initialize_database(config)
    assert b"historic-plaintext-marker-should-be-removed-" not in config.database_path.read_bytes()


def test_pending_cleanup_retries_without_changing_encryption_key(tmp_path, monkeypatch):
    from eeg_backend.infrastructure.persistence import database

    config = Settings(data_dir=tmp_path / "legacy")
    initialize_database(config, revision="0017_patient_display_names")
    with monkeypatch.context() as patch:

        def interrupted(_engine):
            raise RuntimeError("test interrupted cleanup")

        patch.setattr(database, "_finish_patient_protection", interrupted)
        with pytest.raises(RuntimeError, match="test interrupted"):
            initialize_database(config)
    with sqlite3.connect(config.database_path) as db:
        before = db.execute(
            "SELECT key_id,cleanup_complete FROM patient_encryption_state"
        ).fetchone()
        assert before[1] == 0
    initialize_database(config)
    with sqlite3.connect(config.database_path) as db:
        assert db.execute(
            "SELECT key_id,cleanup_complete FROM patient_encryption_state"
        ).fetchone() == (before[0], 1)


def test_wal_plaintext_is_checkpointed_and_truncated_after_migration(tmp_path):
    config = Settings(data_dir=tmp_path / "legacy")
    initialize_database(config, revision="0017_patient_display_names")
    marker = "wal-sensitive-note-marker-92137"
    with sqlite3.connect(config.database_path) as legacy:
        assert legacy.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        legacy.execute(
            "INSERT INTO patients(id,patient_uid,patient_code,name,birth_date,sex,disease_type,"
            "clinical_notes,created_at) VALUES('wal','uid-wal','code-wal','旧患者',"
            "'1990-01-01','unknown','',?,1)",
            (marker,),
        )
        legacy.commit()
        from pathlib import Path

        wal = Path(str(config.database_path) + "-wal")
        assert marker.encode() in wal.read_bytes()
        initialize_database(config)
        assert marker.encode() not in config.database_path.read_bytes()
        assert not wal.exists() or marker.encode() not in wal.read_bytes()
