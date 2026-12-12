"""The optional integration upgrade must not alter clinical IDs or stored records."""

import sqlite3

from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.runtime.settings import Settings


def test_populated_preintegration_database_preserves_clinical_identity_and_file(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0012_unified_identities")
    recording = tmp_path / "records" / "old.edf"
    recording.parent.mkdir()
    original = b"legacy-clinical-file-unchanged"
    recording.write_bytes(original)
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO patients(id,patient_uid,patient_code,name,birth_date,sex,"
            "disease_type,clinical_notes,created_at) VALUES "
            "('202610160001','old-patient-uid','202610160001','旧患者','1990-01-01',"
            "'unknown','','',1)"
        )
        db.execute(
            "INSERT INTO examinations(patient_id,examination_uid,device_name,eeg_number,"
            "recorded_at,duration_seconds,channel_count,sample_rate,filename,storage_key,"
            "size_bytes,source_type) VALUES "
            "('202610160001','old-exam-uid','旧设备','OLD-001',1,60,16,250,'old.edf',"
            "'old.edf',28,'legacy')"
        )
        patient_before = db.execute(
            "SELECT id,patient_uid,patient_code,created_at,deleted_at FROM patients"
        ).fetchall()
        examination_before = db.execute("SELECT * FROM examinations").fetchall()
    initialize_database(settings)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert (
            db.execute(
                "SELECT id,patient_uid,patient_code,created_at,deleted_at FROM patients"
            ).fetchall()
            == patient_before
        )
        assert db.execute("SELECT * FROM examinations").fetchall() == examination_before
        assert db.execute(
            "SELECT enabled FROM integration_configuration WHERE id=1"
        ).fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM integration_clients").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    from datetime import date

    from sqlalchemy.orm import Session

    from eeg_backend.infrastructure.persistence.database import build_engine
    from eeg_backend.infrastructure.persistence.models import Patient

    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            patient = db.get(Patient, "202610160001")
            assert patient.name == patient.display_name == "旧患者"
            assert patient.birth_date == date(1990, 1, 1)
            assert patient.sex == "unknown"
            assert patient.clinical_notes == patient.disease_type == ""
    finally:
        engine.dispose()
    assert recording.read_bytes() == original


def test_legacy_token_upgrade_preserves_secret_and_ignores_former_owner(tmp_path):
    import hashlib

    from fastapi.testclient import TestClient
    from sqlalchemy import inspect

    from eeg_backend.application.exports import ExportManager
    from eeg_backend.application.integration import IntegrationService
    from eeg_backend.infrastructure.persistence.database import build_engine

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0013_integration")
    token = "unchanged-legacy-token-with-more-than-32-bytes"
    hashed = hashlib.sha256(token.encode()).hexdigest()
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO users(id,username,password_hash,role,must_change_password,"
            "is_active,failed_attempts,locked_until) "
            "VALUES(42,'former-owner','unused','doctor',0,0,0,0)"
        )
        db.execute("UPDATE integration_configuration SET enabled=1 WHERE id=1")
        db.execute(
            "INSERT INTO integration_clients(id,name,owner_id,token_hash,token_hint,"
            "generation,active,created_at,last_used_at,expires_at) "
            "VALUES(7,'old application',42,?,'legacy…hint',9,1,100,101,NULL)",
            (hashed,),
        )
        before = db.execute("SELECT * FROM integration_clients WHERE id=7").fetchone()
    initialize_database(settings)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT * FROM integration_clients WHERE id=7").fetchone() == before
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    engine = build_engine(settings)
    columns = {
        column["name"]: column for column in inspect(engine).get_columns("integration_clients")
    }
    assert columns["owner_id"]["nullable"]
    exports = ExportManager(engine, settings)
    service = IntegrationService(engine, exports, settings=settings)
    try:
        with TestClient(service.app) as external:
            headers = {"Authorization": "Bearer " + token}
            response = external.get(
                "/integration/v1/files?examination_code=missing&format=edf", headers=headers
            )
            assert response.status_code == 404, response.text
            # Former account deletion must neither restrict nor invalidate a token.
            with sqlite3.connect(settings.database_path) as db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("DELETE FROM users WHERE id=42")
                assert db.execute(
                    "SELECT owner_id FROM integration_clients WHERE id=7"
                ).fetchone() == (None,)
                assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            assert (
                external.get(
                    "/integration/v1/files?examination_code=missing&format=edf", headers=headers
                ).status_code
                == 404
            )
    finally:
        service.shutdown()
        exports.shutdown()
        engine.dispose()
