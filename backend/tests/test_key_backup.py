import json
import sqlite3

import pytest

from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.infrastructure.security.keys import KeyStore
from eeg_backend.runtime.settings import Settings


@pytest.fixture
def config(tmp_path):
    config = Settings(data_dir=tmp_path / "data")
    initialize_database(config)
    return config


def key_id(config):
    with sqlite3.connect(config.database_path) as db:
        return db.execute("SELECT key_id FROM patient_encryption_state WHERE id=1").fetchone()[0]


def test_key_backup_can_restore_missing_key_without_plaintext(config, tmp_path):
    from eeg_backend.infrastructure.security.backup import export_key_backup, import_key_backup

    identity = key_id(config)
    store = KeyStore(config)
    original = store.load(identity)
    from sqlalchemy.orm import Session

    from eeg_backend.application.patients import create_patient
    from eeg_backend.domain.patients import PatientInput
    from eeg_backend.infrastructure.persistence.database import build_engine
    from eeg_backend.infrastructure.persistence.models import Patient

    engine = build_engine(config)
    try:
        with Session(engine) as db:
            patient_id = create_patient(
                db, PatientInput(name="恢复测试患者", birth_date="2000-01-01", sex="female")
            ).id
    finally:
        engine.dispose()
    backup = tmp_path / "patient-key.recovery"
    export_key_backup(config, backup, "恢复口令-至少十二个字符123")
    assert original not in backup.read_bytes()
    assert original.hex() not in backup.read_text()
    assert store.load(identity) == original
    store.path_for(identity).unlink()
    assert import_key_backup(config, backup, "恢复口令-至少十二个字符123") == identity
    assert store.load(identity) == original
    initialize_database(config)
    engine = build_engine(config)
    try:
        with Session(engine) as db:
            restored = db.get(Patient, patient_id)
            assert restored.name == "恢复测试患者"
            assert restored.birth_date.isoformat() == "2000-01-01"
            assert restored.sex == "female"
    finally:
        engine.dispose()


def test_wrong_recovery_password_or_modified_backup_never_creates_key(config, tmp_path):
    from eeg_backend.infrastructure.security.backup import export_key_backup, import_key_backup
    from eeg_backend.infrastructure.security.fields import FieldEncryptionError

    identity = key_id(config)
    backup = tmp_path / "recovery.json"
    export_key_backup(config, backup, "long-recovery-password-123")
    KeyStore(config).path_for(identity).unlink()
    with pytest.raises(FieldEncryptionError):
        import_key_backup(config, backup, "wrong-password-123")
    assert not KeyStore(config).path_for(identity).exists()
    value = json.loads(backup.read_text())
    value["iterations"] = 1
    backup.write_text(json.dumps(value))
    with pytest.raises(FieldEncryptionError):
        import_key_backup(config, backup, "long-recovery-password-123")
    assert not KeyStore(config).path_for(identity).exists()


def test_backup_is_not_silently_overwritten_or_imported_into_another_database(config, tmp_path):
    from eeg_backend.infrastructure.security.backup import export_key_backup, import_key_backup
    from eeg_backend.infrastructure.security.fields import FieldEncryptionError

    backup = tmp_path / "recovery.json"
    export_key_backup(config, backup, "long-recovery-password-123")
    with pytest.raises(FileExistsError):
        export_key_backup(config, backup, "long-recovery-password-123")
    other = Settings(data_dir=tmp_path / "other")
    initialize_database(other)
    before = KeyStore(other).load(key_id(other))
    with pytest.raises(FieldEncryptionError):
        import_key_backup(other, backup, "long-recovery-password-123")
    assert KeyStore(other).load(key_id(other)) == before


def test_recovery_cli_can_restore_key_before_database_initialization(config, tmp_path):
    import os
    import subprocess
    import sys

    from eeg_backend.infrastructure.security.backup import export_key_backup

    password = "fictional-cli-recovery-password-123"
    backup = tmp_path / "cli.recovery"
    identity = key_id(config)
    original = KeyStore(config).load(identity)
    export_key_backup(config, backup, password)
    KeyStore(config).path_for(identity).unlink()
    result = subprocess.run(
        [sys.executable, "-m", "eeg_backend.cli", "crypto-import-key", str(backup)],
        input=password + "\n",
        text=True,
        capture_output=True,
        env={**os.environ, "EEG_DATA_DIR": str(config.data_dir)},
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "已恢复" in result.stdout
    assert password not in result.stdout + result.stderr
    assert KeyStore(config).load(identity) == original
