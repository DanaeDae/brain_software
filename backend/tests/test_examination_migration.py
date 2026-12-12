import json
import sqlite3
import sys
import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from eeg_backend.application.examination_backfill import backfill_examination_identity
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import Examination
from eeg_backend.runtime.settings import Settings


def staged_record(settings: Settings) -> tuple[str, int]:
    initialize_database(settings, "0004_examination_identity")
    engine = build_engine(settings)
    with Session(engine) as db:
        patient_id = "202611040001"
        db.execute(
            text(
                "INSERT INTO patients(id,name,birth_date,sex,disease_type,clinical_notes,"
                "created_at) "
                "VALUES (:id,'迁移测试患者','1990-01-01','unknown','','',1)"
            ),
            {"id": patient_id},
        )
        result = db.execute(
            text(
                "INSERT INTO examinations (patient_id, device_name, eeg_number, recorded_at, "
                "duration_seconds, channel_count, sample_rate, filename, storage_key, size_bytes) "
                "VALUES (:patient, NULL, NULL, :now, 60, 32, 1000, "
                "'migration.edf', 'migration.edf', 12)"
            ),
            {"patient": patient_id, "now": int(time.time())},
        )
        record_id = result.lastrowid
        db.commit()
        result = patient_id, record_id
    engine.dispose()
    return result


def test_final_migration_stops_before_modifying_unmapped_records(tmp_path):
    settings = Settings(data_dir=tmp_path)
    patient_id, record_id = staged_record(settings)

    with pytest.raises(RuntimeError, match=f"{record_id}"):
        initialize_database(settings)

    with sqlite3.connect(settings.database_path) as db:
        row = db.execute(
            "SELECT patient_id, device_name, eeg_number FROM examinations WHERE id = ?",
            (record_id,),
        ).fetchone()
    assert row == (patient_id, None, None)


def test_backfill_applies_real_values_and_finalizes_constraints(tmp_path):
    settings = Settings(data_dir=tmp_path)
    _, record_id = staged_record(settings)
    mapping = tmp_path / "identities.json"
    mapping.write_text(
        json.dumps({str(record_id): {"device_name": "PONY", "eeg_number": "EEG-001"}}),
        encoding="utf-8",
    )

    assert backfill_examination_identity(settings, mapping) == 1

    with sqlite3.connect(settings.database_path) as db:
        columns = {row[1]: row[3] for row in db.execute("PRAGMA table_info(examinations)")}
        values = db.execute(
            "SELECT device_name, eeg_number FROM examinations WHERE id = ?", (record_id,)
        ).fetchone()
        unique_indexes = db.execute("PRAGMA index_list(examinations)").fetchall()
    assert columns["device_name"] == 1 and columns["eeg_number"] == 1
    assert values == ("PONY", "EEG-001")
    assert any(index[1] == "uq_examinations_eeg_number" and index[2] for index in unique_indexes)


def test_backfill_rejects_duplicate_or_incomplete_mapping_without_updates(tmp_path):
    settings = Settings(data_dir=tmp_path)
    _, first_id = staged_record(settings)
    engine = build_engine(settings)
    with Session(engine) as db:
        patient_id = "202611040002"
        db.execute(
            text(
                "INSERT INTO patients(id,name,birth_date,sex,disease_type,clinical_notes,"
                "created_at) "
                "VALUES (:id,'迁移测试患者2','1990-01-01','unknown','','',1)"
            ),
            {"id": patient_id},
        )
        inserted = db.execute(
            text(
                "INSERT INTO examinations (patient_id, device_name, eeg_number, recorded_at, "
                "duration_seconds, channel_count, sample_rate, filename, storage_key, size_bytes) "
                "VALUES (:patient, NULL, NULL, :now, 60, 32, 1000, "
                "'migration-2.edf', 'migration-2.edf', 12)"
            ),
            {"patient": patient_id, "now": int(time.time())},
        )
        second_id = inserted.lastrowid
        db.commit()
    engine.dispose()
    mapping = tmp_path / "identities.json"
    mapping.write_text(
        json.dumps(
            {
                str(first_id): {"device_name": "PONY", "eeg_number": "DUP"},
                str(second_id): {"device_name": "PONY", "eeg_number": "DUP"},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="重复"):
        backfill_examination_identity(settings, mapping)

    with sqlite3.connect(settings.database_path) as db:
        assert db.execute(
            "SELECT device_name, eeg_number FROM examinations WHERE id = ?", (first_id,)
        ).fetchone() == (None, None)


def test_final_unique_index_keeps_deleted_eeg_number_reserved(tmp_path):
    settings = Settings(data_dir=tmp_path)
    _, record_id = staged_record(settings)
    mapping = tmp_path / "identities.json"
    mapping.write_text(
        json.dumps({str(record_id): {"device_name": "PONY", "eeg_number": "EEG-001"}}),
        encoding="utf-8",
    )
    backfill_examination_identity(settings, mapping)

    engine = build_engine(settings)
    with Session(engine) as db:
        row = db.get(Examination, record_id)
        row.deleted_at = int(time.time())
        db.commit()
        db.add(
            Examination(
                patient_id=row.patient_id,
                device_name="PONY",
                eeg_number="EEG-001",
                recorded_at=int(time.time()),
                duration_seconds=1,
                channel_count=1,
                sample_rate=1,
                filename="duplicate.edf",
                storage_key="duplicate.edf",
                size_bytes=1,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
    engine.dispose()


def test_cli_backfill_can_finalize_an_old_database(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    _, record_id = staged_record(settings)
    mapping = tmp_path / "identities.json"
    mapping.write_text(
        json.dumps({str(record_id): {"device_name": "PONY", "eeg_number": "CLI-001"}}),
        encoding="utf-8",
    )
    from eeg_backend import cli

    monkeypatch.setattr(cli, "Settings", lambda: settings)
    monkeypatch.setattr(
        sys,
        "argv",
        ["eeg-backend", "backfill-examination-identity", str(mapping)],
    )
    cli.main()

    with sqlite3.connect(settings.database_path) as db:
        assert db.execute(
            "SELECT device_name, eeg_number FROM examinations WHERE id = ?", (record_id,)
        ).fetchone() == ("PONY", "CLI-001")


@pytest.mark.parametrize(
    "field, value",
    [("duration_seconds", 0), ("sample_rate", 0), ("recorded_at", -1), ("size_bytes", -1)],
)
def test_final_schema_rejects_invalid_numeric_examination_values(tmp_path, field, value):
    settings = Settings(data_dir=tmp_path)
    _, record_id = staged_record(settings)
    mapping = tmp_path / "identities.json"
    mapping.write_text(
        json.dumps({str(record_id): {"device_name": "PONY", "eeg_number": "NUM-001"}}),
        encoding="utf-8",
    )
    backfill_examination_identity(settings, mapping)

    engine = build_engine(settings)
    with Session(engine) as db:
        row = db.get(Examination, record_id)
        setattr(row, field, value)
        with pytest.raises(IntegrityError):
            db.commit()
    engine.dispose()
