import sqlite3

import pytest

from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.runtime.settings import Settings


def test_upgrade_preserves_existing_patient_and_adds_indexes(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0010_default_admin_password")
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO patients (id,name,birth_date,sex,disease_type,clinical_notes,created_at) "
            "VALUES ('202001010001','真实姓名','2000-01-01','unknown','','',1)"
        )
    initialize_database(settings, "0011_database_integrity")
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT id,name FROM patients").fetchall() == [
            ("202001010001", "真实姓名")
        ]
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        indexes = {r[1] for r in db.execute("PRAGMA index_list(examinations)")}
        assert {"ix_examinations_active_patient_time", "ix_examinations_active_time"} <= indexes
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE patients SET sex='invalid'")


def test_migration_rejects_invalid_existing_values_without_data_loss(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0010_default_admin_password")
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO patients (id,name,birth_date,sex,disease_type,clinical_notes,created_at) "
            "VALUES ('202001010001','测试','2000-01-01','invalid','','',1)"
        )
    with pytest.raises(RuntimeError, match="patients"):
        initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT sex FROM patients").fetchone()[0] == "invalid"
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_sqlite_busy_timeout_is_below_frontend_deadline(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    engine = build_engine(settings)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one() == 5000
    engine.dispose()
