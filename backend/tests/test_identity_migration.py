"""Compatibility only: preserve databases already upgraded before ID rollout withdrawal."""

import sqlite3
from uuid import UUID

from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.runtime.settings import Settings


def test_upgrade_preserves_legacy_keys_paths_and_allocates_identity_only_once(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0011_database_integrity")
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO"
            " patients(id,name,birth_date,sex,disease_type,clinical_notes,created_at)"
            " VALUES ('202610160001','旧患者','1990-01-01','unknown','','',1)"
        )
        db.execute(
            "INSERT INTO"
            " examinations(patient_id,device_name,eeg_number,recorded_at,"
            "duration_seconds,channel_count,sample_rate,filename,storage_key,"
            "size_bytes,source_type) VALUES"
            " ('202610160001','旧设备','OLD-001',1,60,16,250,'old.edf',"
            "'unchanged/old.edf',120,'legacy')"
        )
    initialize_database(settings, "0012_unified_identities")
    with sqlite3.connect(settings.database_path) as db:
        patient = db.execute("SELECT id,patient_uid,patient_code FROM patients").fetchone()
        exam = db.execute(
            "SELECT id,examination_uid,eeg_number,storage_key FROM examinations"
        ).fetchone()
        file = db.execute(
            "SELECT file_uid,examination_uid,file_code,filename,storage_key,sha256"
            " FROM record_files"
        ).fetchone()
        node = db.execute("SELECT node_uid FROM identity_configuration").fetchone()
        assert patient[0] == patient[2] == "202610160001"
        assert UUID(patient[1]).version == UUID(exam[1]).version == UUID(file[0]).version == 4
        assert file[1] == exam[1]
        assert exam[2:] == ("OLD-001", "unchanged/old.edf")
        assert file[2:] == (f"LEGACY-{file[0]}", "old.edf", "unchanged/old.edf", None)
        # Replay upgrade after an interrupted runner lost only the version stamp.
        db.execute("UPDATE alembic_version SET version_num='0011_database_integrity'")
    initialize_database(settings, "0012_unified_identities")
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT id,patient_uid,patient_code FROM patients").fetchone() == patient
        assert (
            db.execute(
                "SELECT id,examination_uid,eeg_number,storage_key FROM examinations"
            ).fetchone()
            == exam
        )
        assert (
            db.execute(
                "SELECT"
                " file_uid,examination_uid,file_code,filename,storage_key,sha256 FROM record_files"
            ).fetchone()
            == file
        )
        assert db.execute("SELECT node_uid FROM identity_configuration").fetchone() == node
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_failed_upgrade_rolls_back_all_identity_schema_and_data(tmp_path, monkeypatch):
    import pytest

    from eeg_backend.infrastructure.persistence.models import RecordFile

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0011_database_integrity")

    def fail_registry(*args, **kwargs):
        raise RuntimeError("simulated storage failure")

    monkeypatch.setattr(RecordFile.__table__, "create", fail_registry)
    with pytest.raises(RuntimeError, match="simulated storage failure"):
        initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0011_database_integrity",
        )
        assert "patient_uid" not in {row[1] for row in db.execute("PRAGMA table_info(patients)")}
        assert (
            db.execute(
                "SELECT name FROM sqlite_master WHERE name='identity_configuration'"
            ).fetchall()
            == []
        )


def test_identity_downgrade_requires_backup_restore(tmp_path):
    from pathlib import Path

    import pytest
    from alembic import command
    from alembic.config import Config

    from eeg_backend.infrastructure.persistence.database import build_engine

    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0012_unified_identities")
    engine = build_engine(settings)
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).parents[1] / "src/eeg_backend/infrastructure/persistence/migrations"),
    )
    try:
        with engine.begin() as db:
            config.attributes["connection"] = db
            with pytest.raises(RuntimeError, match="恢复升级前备份"):
                command.downgrade(config, "0011_database_integrity")
        with engine.connect() as db:
            assert (
                db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
                == "0012_unified_identities"
            )
    finally:
        engine.dispose()
