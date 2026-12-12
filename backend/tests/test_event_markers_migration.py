import hashlib
import sqlite3
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from eeg_backend.application.auth import create_user
from eeg_backend.application.events import save_definitions
from eeg_backend.domain.events import EventDefinitionBatch
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.runtime.settings import Settings


def test_fresh_schema_and_seed(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        rows = db.execute(
            "SELECT code,name,english_name FROM event_definitions "
            "WHERE deleted_at IS NULL AND type='preset' AND created_by IS NULL AND version=1 "
            "ORDER BY created_at,event_uid"
        ).fetchall()
        assert rows == [
            ("EYE-01", "眨眼", "blink"),
            ("EYE-02", "闭眼", "eyes_closed"),
            ("EYE-03", "眼球运动", "eye_movement"),
            ("FAC-01", "头部运动", "head_movement"),
            ("FAC-02", "皱眉", "frown"),
            ("FAC-03", "咀嚼", "chewing"),
            ("FAC-04", "说话", "talking"),
            ("RES-01", "吞咽", "swallow"),
            ("RES-02", "咳嗽", "cough"),
            ("RES-03", "打哈欠", "yawn"),
            ("LIM-01", "身体移动", "body_movement"),
            ("LIM-02", "手臂动作", "arm_movement"),
            ("STA-01", "困倦", "drowsy"),
            ("TEC-01", "电极异常", "electrode_issue"),
            ("CTL-01", "试次开始", "trial_start"),
            ("CTL-02", "试次结束", "trial_end"),
            ("CTL-03", "组块开始", "block_start"),
            ("CTL-04", "组块结束", "block_end"),
            ("CTL-05", "休息开始", "rest_start"),
            ("CTL-06", "休息结束", "rest_end"),
            ("CTL-07", "实验开始", "exp_start"),
            ("CTL-08", "实验结束", "exp_end"),
        ]
        assert db.execute(
            "SELECT count(DISTINCT category),count(description) FROM event_definitions "
            "WHERE deleted_at IS NULL"
        ).fetchone() == (7, 22)
        assert len(db.execute("PRAGMA foreign_key_list(examination_event_markers)").fetchall()) == 5
        assert db.execute("SELECT count(*) FROM examination_event_markers").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute(
            "SELECT count(*) FROM event_definitions WHERE deleted_at IS NULL"
        ).fetchone() == (22,)


def test_populated_upgrade_preserves_identity_and_record(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0014_integration_global_tokens")
    sample_file = tmp_path / "original.eeg"
    sample_file.write_bytes(b"unchanged-original-samples")
    checksum = hashlib.sha256(sample_file.read_bytes()).hexdigest()
    exam_uid = str(uuid4())
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO users(id,username,password_hash,is_active,failed_attempts,"
            "locked_until,role,must_change_password) VALUES(700,'old','hash',1,0,0,'doctor',0)"
        )
        db.execute(
            "INSERT INTO patients(id,patient_uid,patient_code,name,birth_date,sex,"
            "disease_type,clinical_notes,created_at) VALUES('old',?,'OLD','旧患者',"
            "'1990-01-01','unknown','','',1)",
            (str(uuid4()),),
        )
        db.execute(
            "INSERT INTO examinations(examination_uid,patient_id,device_name,eeg_number,"
            "recorded_at,duration_seconds,channel_count,sample_rate,filename,"
            "storage_key,size_bytes,source_type) VALUES(?,'old','旧设备','OLD-001',1,10,8,"
            "250,'original.eeg','original.eeg',26,'legacy')",
            (exam_uid,),
        )
        before = {
            table: db.execute(f"SELECT * FROM {table}").fetchall()
            for table in [
                "identity_configuration",
                "patients",
                "users",
                "examinations",
                "record_files",
            ]
        }
    initialize_database(settings, "0015_playback_event_markers")
    initialize_database(settings, "0015_playback_event_markers")
    with sqlite3.connect(settings.database_path) as db:
        for table, rows in before.items():
            assert db.execute(f"SELECT * FROM {table}").fetchall() == rows
        assert db.execute("SELECT count(*) FROM event_definitions").fetchone() == (3,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert hashlib.sha256(sample_file.read_bytes()).hexdigest() == checksum


@pytest.mark.parametrize("delete_edited", [False, True])
def test_preset_key_upgrade_preserves_events_and_historical_markers(tmp_path, delete_edited):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0017_patient_display_names")
    create_user(settings, "doctor", "Doctor123456")
    examination_uid = str(uuid4())
    with sqlite3.connect(settings.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        # Insert the legacy rows before the patient-encryption migration.
        db.execute(
            "INSERT INTO patients(id,patient_uid,patient_code,name,birth_date,sex,"
            "disease_type,clinical_notes,created_at) VALUES('old',?,'OLD','旧患者',"
            "'1990-01-01','unknown','','',1)",
            (str(uuid4()),),
        )
        db.execute(
            "INSERT INTO examinations(examination_uid,patient_id,device_name,eeg_number,"
            "recorded_at,duration_seconds,channel_count,sample_rate,filename,"
            "storage_key,size_bytes,source_type) VALUES(?,'old','旧设备','OLD-001',1,10,8,"
            "250,'original.eeg','original.eeg',26,'legacy')",
            (examination_uid,),
        )
    initialize_database(settings, "0019_montage_settings")
    with sqlite3.connect(settings.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        assert "preset_key" not in {
            row[1] for row in db.execute("PRAGMA table_info(event_definitions)")
        }
        uids = dict(db.execute("SELECT code,event_uid FROM event_definitions"))
        actor = db.execute("SELECT id FROM users WHERE username='doctor'").fetchone()[0]
        db.execute(
            "INSERT INTO examination_event_markers(marker_uid,creation_payload_hash,"
            "examination_uid,event_uid,sample_index,event_name_snapshot,event_code_snapshot,"
            "event_color_snapshot,created_by,created_at) "
            "SELECT event_uid,'hash',?,"
            "event_uid,0,name,code,color,?,1 FROM event_definitions",
            (examination_uid, actor),
        )
    custom_uid = str(uuid4())
    engine = build_engine(settings)
    try:
        with Session(engine) as db:
            save_definitions(
                db,
                actor,
                EventDefinitionBatch.model_validate(
                    {
                        "updated": [
                            {
                                "event_uid": uids["FIXATION"],
                                "version": 1,
                                "name": "已修改的注视",
                                "code": "CHANGED",
                                "color": "#102030",
                            }
                        ],
                        "deleted": [{"event_uid": uids["BUTTON"], "version": 1}],
                        "created": [
                            {
                                "event_uid": custom_uid,
                                "name": "按键",
                                "code": "BUTTON",
                                "color": "#875500",
                            }
                        ],
                    }
                ),
            )
            if delete_edited:
                save_definitions(
                    db,
                    actor,
                    EventDefinitionBatch.model_validate(
                        {
                            "deleted": [{"event_uid": uids["FIXATION"], "version": 2}],
                        }
                    ),
                )
    finally:
        engine.dispose()

    with sqlite3.connect(settings.database_path) as db:
        before_events = db.execute("SELECT * FROM event_definitions ORDER BY event_uid").fetchall()
        before_markers = db.execute(
            "SELECT * FROM examination_event_markers ORDER BY marker_uid"
        ).fetchall()
        assert len(before_markers) == 3
    initialize_database(settings, "0020_event_preset_keys")
    initialize_database(settings, "0020_event_preset_keys")
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0020_event_preset_keys",
        )
        events = db.execute("SELECT * FROM event_definitions ORDER BY event_uid").fetchall()
        assert [row[:-1] for row in events] == before_events
        assert dict(db.execute("SELECT event_uid,preset_key FROM event_definitions")) == {
            uids["BLINK"]: "blink",
            uids["BUTTON"]: "button",
            uids["FIXATION"]: None,
            custom_uid: None,
        }
        assert (
            db.execute("SELECT * FROM examination_event_markers ORDER BY marker_uid").fetchall()
            == before_markers
        )
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE event_definitions SET preset_key='button' WHERE event_uid=?",
                (uids["FIXATION"],),
            )
        db.execute(
            "UPDATE event_definitions SET name='闭眼', code='EYE-02' WHERE event_uid=?",
            (custom_uid,),
        )
        extra_uid = str(uuid4())
        db.execute(
            "INSERT INTO event_definitions(event_uid,name,code,color,type,created_at) "
            "VALUES(?,'闭眼（自定义）','EYE_02_CUSTOM','#0071E3','custom',1)",
            (extra_uid,),
        )

    initialize_database(settings)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute(
            "SELECT count(*) FROM event_definitions WHERE type='preset' AND deleted_at IS NULL"
        ).fetchone() == (22,)
        assert db.execute(
            "SELECT count(*),count(DISTINCT upper(color)) FROM event_definitions "
            "WHERE deleted_at IS NULL"
        ).fetchone() == (24, 24)
        assert db.execute(
            "SELECT color FROM event_definitions WHERE event_uid=?", (extra_uid,)
        ).fetchone() == ("#0071E3",)
        assert db.execute(
            "SELECT color,version FROM event_definitions WHERE preset_key='eye-01'"
        ).fetchone() == ("#54519C", 2)
        assert db.execute(
            "SELECT name,code,version,deleted_at FROM event_definitions WHERE event_uid=?",
            (custom_uid,),
        ).fetchone() == ("闭眼（自定义2）", "EYE_02_CUSTOM2", 2, None)
        assert db.execute(
            "SELECT name,code,version,deleted_at FROM event_definitions WHERE event_uid=?",
            (extra_uid,),
        ).fetchone() == ("闭眼（自定义）", "EYE_02_CUSTOM", 1, None)
        assert db.execute(
            "SELECT count(*) FROM event_definitions WHERE type='preset' AND deleted_at IS NOT NULL"
        ).fetchone() == (3,)
        assert (
            db.execute("SELECT * FROM examination_event_markers ORDER BY marker_uid").fetchall()
            == before_markers
        )
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_marker_constraints_and_active_unique_keys(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    with sqlite3.connect(settings.database_path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        event = db.execute(
            "SELECT event_uid,name,code,color FROM event_definitions LIMIT 1"
        ).fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO event_definitions(event_uid,name,code,color,type,version,"
                "created_at) VALUES(?,?,?,'#0071E3','custom',1,1)",
                (str(uuid4()), event[1], "TEST"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO event_definitions(event_uid,name,code,color,type,version,"
                "created_at) VALUES(?,'测试','TEST','#0071E3','custom',0,1)",
                (str(uuid4()),),
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO examination_event_markers(marker_uid,creation_payload_hash,"
                "examination_uid,event_uid,sample_index,event_name_snapshot,"
                "event_code_snapshot,event_color_snapshot,created_by,created_at,"
                "version) VALUES(?,'hash','missing',?,-1,'名','CODE','#0071E3',99999,1,1)",
                (str(uuid4()), event[0]),
            )
