import sqlite3
from datetime import UTC, datetime

from eeg_backend.domain.audit import AuditEvent
from eeg_backend.infrastructure.persistence.audit_store import AuditStore


def event(identity="first"):
    return AuditEvent(
        event_id=identity, occurred_at=datetime.now(UTC), actor_type="account",
        actor="doctor", source="local", action="patient.detail",
        object_type="patient", object_id="202611130001", result="success",
    )


def test_append_deduplicates_and_detects_missing_middle(tmp_path):
    store = AuditStore(tmp_path / "audit.sqlite3", b"independent-key!")
    store.initialize()
    assert store.append(event()) == store.append(event())
    store.append(event("second"))
    store.append(event("third"))
    assert store.verify().healthy
    with sqlite3.connect(store.path) as db:
        db.execute("DROP TRIGGER audit_no_delete")
        db.execute("DELETE FROM events WHERE seq=2")
    result = store.verify()
    assert not result.healthy
    assert result.first_invalid == 2


def test_existing_empty_file_is_not_reinitialized(tmp_path):
    path = tmp_path / "audit.sqlite3"
    path.touch()
    assert not AuditStore(path, b"independent-key!").verify().healthy
    assert path.stat().st_size == 0
