import sqlite3

import pytest

from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.runtime.settings import Settings


def test_upgrade_keeps_legacy_devices_and_enforces_distinct_ab32_udns(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config, "0023_bandpass_presets")
    with sqlite3.connect(config.database_path) as db:
        values = (
            "INSERT INTO devices (name,device_type,serial_number,channel_count,"
            "default_sample_rate,created_at,updated_at) VALUES ('采集盒','AB-32',?,32,1000,1,1)"
        )
        db.execute(values, ("AB_EEG_12345678",))
        db.execute(values, ("AB_EEG_87654321",))
    initialize_database(config)
    with sqlite3.connect(config.database_path) as db:
        assert db.execute("SELECT id,ab32_udn FROM devices ORDER BY id").fetchall() == [
            (1, None), (2, None)
        ]
        udn = "uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        db.execute("UPDATE devices SET ab32_udn=? WHERE id=1", (udn,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE devices SET ab32_udn=? WHERE id=2", (udn,))
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_upgrade_preserves_legacy_examination(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config, "0005_examination_identity_constraints")
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "INSERT INTO patients (id,name,birth_date,sex,disease_type,clinical_n"
            "otes,created_at) VALUES ('202610160001','旧患者','1990-01-01','male',''"
            ",'',1)"
        )
        db.execute(
            "INSERT INTO examinations (id,patient_id,device_name,eeg_number,recor"
            "ded_at,duration_seconds,channel_count,sample_rate,filename,storage_k"
            "ey,size_bytes) VALUES (1,'202610160001','旧设备','OLD-1',10,90,32,500,'"
            "a.edf','a.edf',100)"
        )
        before = db.execute("SELECT * FROM examinations").fetchone()
    initialize_database(config)
    initialize_database(config)
    with sqlite3.connect(config.database_path) as db:
        row = db.execute("SELECT * FROM examinations").fetchone()
        assert row[: len(before)] == before
        assert db.execute("SELECT device_id,device_snapshot FROM examinations").fetchone() == (
            None,
            None,
        )
        assert db.execute(
            "SELECT acquisition_session_id,source_type FROM examinations"
        ).fetchone() == (None, "legacy")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT count(*) FROM devices").fetchone()[0] == 0
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name='work_schemes'").fetchone()
            is None
        )


def test_configuration_constraints(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config, "0007_acquisition_sessions")
    with sqlite3.connect(config.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        device_sql = (
            "INSERT INTO devices (name,device_type,serial_number,channel_count,de"
            "fault_sample_rate,created_at,updated_at) VALUES ('设备','Pony',?,32,50"
            "0,1,1)"
        )
        db.execute(device_sql, (None,))
        db.execute(device_sql, (None,))
        db.execute(device_sql, ("SERIAL-1",))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(device_sql, ("SERIAL-1",))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE devices SET channel_count=0 WHERE id=1")
        scheme_sql = (
            "INSERT INTO work_schemes (name,is_default,eeg_channel_count,differen"
            "tial_channel_count,external_channel_count,eeg_group_count,eeg_headbo"
            "x_count,differential_headbox_count,distributed_headbox_count,created"
            "_at,updated_at) VALUES ('方案',?,24,8,0,0,1,1,1,1,1)"
        )
        db.execute(scheme_sql, (1,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(scheme_sql, (1,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE work_schemes SET disabled_at=2 WHERE id=1")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE work_schemes SET eeg_channel_count=-1 WHERE id=1")
        db.execute(
            "INSERT INTO patients (id,name,birth_date,sex,disease_type,clinical_n"
            "otes,created_at) VALUES ('202610160001','患者','1990-01-01','male','',"
            "'',1)"
        )
        db.execute(
            "INSERT INTO examinations (id,patient_id,device_name,eeg_number,recor"
            "ded_at,duration_seconds,channel_count,sample_rate,filename,storage_k"
            "ey,size_bytes) VALUES (1,'202610160001','设备','EEG-1',10,90,32,500,'a"
            ".edf','a.edf',100)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE examinations SET device_id=1 WHERE id=1")
        db.execute(
            "UPDATE examinations SET device_id=1,work_scheme_id=1,device_snapshot"
            "='{}',work_scheme_snapshot='{}' WHERE id=1"
        )
        for table in ["devices", "work_schemes"]:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(f"DELETE FROM {table} WHERE id=1")


def test_downgrade_keeps_legacy_records(tmp_path):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    from eeg_backend.infrastructure.persistence.database import build_engine

    config = Settings(data_dir=tmp_path)
    initialize_database(config, "0011_database_integrity")
    engine = build_engine(config)
    migration = Config()
    migration.set_main_option(
        "script_location",
        str(Path(__file__).parents[1] / "src/eeg_backend/infrastructure/persistence/migrations"),
    )
    with engine.begin() as connection:
        migration.attributes["connection"] = connection
        command.downgrade(migration, "0005_examination_identity_constraints")
    with sqlite3.connect(config.database_path) as db:
        assert "device_id" not in [r[1] for r in db.execute("PRAGMA table_info(examinations)")]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    engine.dispose()


def test_remove_schemes_preserves_linked_record_and_session(tmp_path):
    import json

    config = Settings(data_dir=tmp_path)
    initialize_database(config, "0007_acquisition_sessions")
    snapshot = {
        "patient_id": "202610160001",
        "device_id": 1,
        "device_snapshot": {"name": "原设备"},
        "work_scheme_id": 1,
        "work_scheme_snapshot": {"name": "原方案"},
    }
    with sqlite3.connect(config.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute(
            "INSERT INTO users (id,username,password_hash,is_active,failed_attempts,l"
            "ocked_until) VALUES (1,'demo','test',1,0,0)"
        )
        db.execute(
            "INSERT INTO patients (id,name,birth_date,sex,disease_type,clinical_notes"
            ",created_at) VALUES ('202610160001','患者','1990-01-01','male','','',1)"
        )
        db.execute(
            "INSERT INTO devices (id,name,device_type,channel_count,default_sample_ra"
            "te,created_at,updated_at) VALUES (1,'原设备','Pony',32,500,1,1)"
        )
        db.execute(
            "INSERT INTO work_schemes (id,name,is_default,eeg_channel_count,different"
            "ial_channel_count,external_channel_count,eeg_group_count,eeg_headbox_cou"
            "nt,differential_headbox_count,distributed_headbox_count,created_at,updat"
            "ed_at) VALUES (1,'原方案',1,24,8,0,0,1,1,1,1,1)"
        )
        db.execute(
            "INSERT INTO acquisition_sessions (id,owner_id,patient_id,device_id,work_"
            "scheme_id,request_key,state,snapshot,created_at) VALUES ('session-1',1,'"
            "202610160001',1,1,'request-1','completed',?,1)",
            (json.dumps(snapshot),),
        )
        db.execute(
            "INSERT INTO examinations (id,patient_id,device_name,eeg_number,recorded_"
            "at,duration_seconds,channel_count,sample_rate,filename,storage_key,size_"
            "bytes,device_id,work_scheme_id,device_snapshot,work_scheme_snapshot,acqu"
            "isition_session_id,source_type) VALUES (1,'202610160001','原设备','EEG-1',1"
            "0,90,32,500,'a.edf','a.edf',100,1,1,'{}','{}','session-1','synthetic')"
        )
    initialize_database(config)
    initialize_database(config)
    with sqlite3.connect(config.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute(
            "SELECT id,device_id,device_snapshot,acquisition_session_id,storage_key F"
            "ROM examinations"
        ).fetchone() == (1, 1, "{}", "session-1", "a.edf")
        archived = dict(
            db.execute(
                "SELECT entity, payload FROM retired_work_scheme_archive "
                "WHERE entity IN ('scheme', 'examination', 'session')"
            ).fetchall()
        )
        assert json.loads(archived["scheme"])["name"] == "原方案"
        assert json.loads(archived["examination"])["work_scheme_id"] == 1
        assert json.loads(archived["session"])["work_scheme_id"] == 1
        assert db.execute("SELECT name FROM devices").fetchone() == ("原设备",)
        assert json.loads(
            db.execute("SELECT snapshot FROM acquisition_sessions").fetchone()[0]
        ) == {k: v for k, v in snapshot.items() if not k.startswith("work_scheme")}
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name='work_schemes'").fetchone()
            is None
        )
        for table in ("examinations", "acquisition_sessions"):
            assert not any(
                row[1].startswith("work_scheme")
                for row in db.execute(f"PRAGMA table_info({table})")
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM devices WHERE id=1")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM acquisition_sessions WHERE id='session-1'")


def test_populated_downgrade_is_rejected_before_schema_changes(tmp_path):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    from eeg_backend.infrastructure.persistence.database import build_engine

    config = Settings(data_dir=tmp_path)
    initialize_database(config, "0011_database_integrity")
    with sqlite3.connect(config.database_path) as db:
        db.execute(
            "INSERT INTO users (id,username,password_hash,is_active,failed_attempts,l"
            "ocked_until) VALUES (1,'demo','test',1,0,0)"
        )
        db.execute(
            "INSERT INTO patients (id,name,birth_date,sex,disease_type,clinical_notes"
            ",created_at) VALUES ('202610160001','患者','1990-01-01','male','','',1)"
        )
        db.execute(
            "INSERT INTO devices (id,name,device_type,channel_count,default_sample_ra"
            "te,created_at,updated_at) VALUES (1,'设备','Pony',32,500,1,1)"
        )
        db.execute(
            "INSERT INTO acquisition_sessions (id,owner_id,patient_id,device_id,reque"
            "st_key,state,created_at) VALUES ('session-1',1,'202610160001',1,'request"
            "-1','completed',1)"
        )
    migration = Config()
    migration.set_main_option(
        "script_location",
        str(Path(__file__).parents[1] / "src/eeg_backend/infrastructure/persistence/migrations"),
    )
    engine = build_engine(config)
    try:
        with engine.begin() as connection:
            migration.attributes["connection"] = connection
            with pytest.raises(RuntimeError, match="无法恢复已删除的工作方案"):
                command.downgrade(migration, "0007_acquisition_sessions")
        with sqlite3.connect(config.database_path) as db:
            assert (
                db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
                == "0010_default_admin_password"
            )
            assert (
                db.execute("SELECT name FROM sqlite_master WHERE name='work_schemes'").fetchone()
                is None
            )
            assert db.execute("SELECT id FROM acquisition_sessions").fetchone() == ("session-1",)
    finally:
        engine.dispose()
