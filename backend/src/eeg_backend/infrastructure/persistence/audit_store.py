"""Independent local audit file. Only the writer uses a write connection."""

import hashlib
import hmac
import json
import os
import sqlite3
import stat
import sys
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from eeg_backend.domain.audit import AuditEvent, AuditVerification
from eeg_backend.infrastructure.security.keys import KeyStore
from eeg_backend.runtime.settings import Settings

SCHEMA = """
CREATE TABLE events (
    seq INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL, mac TEXT NOT NULL
);
CREATE TABLE identity (id INTEGER PRIMARY KEY CHECK (id=1), mac TEXT NOT NULL);
CREATE INDEX audit_time ON events (json_extract(payload, '$.occurred_at'), seq);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'append only'); END;
"""
FILTERS = {"actor", "source", "action", "object_id", "result"}


class AuditIntegrityError(ValueError):
    """An audit snapshot cannot be verified."""


def audit_directory(settings: Settings) -> Path:
    if sys.platform == "win32":
        profile = os.environ.get("LOCALAPPDATA", "")
        if not Path(profile).is_absolute():
            raise OSError("Local application data is unavailable")
        identity = hashlib.sha256(
            os.path.normcase(str(settings.database_path)).encode()
        ).hexdigest()[:24]
        return Path(profile) / "Aible" / "DigitalEEG" / "audit" / identity
    return settings.database_path.parent / "audit"


def read_audit_store(directory, keys):
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise OSError("Invalid audit directory")
    if sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise OSError("Audit directory must be private")
    identity = directory / "key-id"
    path = directory / "audit.sqlite3"
    metadata = identity.lstat()
    if not stat.S_ISREG(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & 0x400:
        raise OSError("Invalid audit identity")
    with identity.open(encoding="ascii") as stream:
        key = keys.load(stream.read(64).strip())
    return AuditStore(path, key)


def open_audit_store(settings: Settings):
    directory = audit_directory(settings)
    keys = KeyStore(settings)
    if directory.exists() or directory.is_symlink():
        return read_audit_store(directory, keys)
    directory.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    # Publish the key reference and initialized database together.
    with TemporaryDirectory(prefix=".audit-init-", dir=directory.parent) as temp:
        staged = Path(temp) / "store"
        staged.mkdir(mode=0o700)
        key_id = str(uuid4())
        key = keys.create(key_id)
        AuditStore(staged / "audit.sqlite3", key).initialize()
        with (staged / "key-id").open("x", encoding="ascii") as stream:
            stream.write(key_id)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            staged.rename(directory)
        except OSError:
            if not directory.is_dir():
                raise
    return read_audit_store(directory, keys)


class AuditStore:
    def __init__(self, path: Path, key: bytes):
        self.path = path
        self._key = key

    def _mac(self, value: str) -> str:
        return hmac.new(self._key, value.encode(), "sha256").hexdigest()

    def initialize(self):
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(self._connect(write=True)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("INSERT INTO identity VALUES (1, ?)", (self._mac("eeg-audit-v1"),))

    def _connect(self, *, write=False):
        info = self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise OSError("Invalid audit file")
        mode = "rw" if write else "ro"
        db = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True, timeout=0.25)
        if write:
            db.execute("PRAGMA synchronous=FULL")
        return db

    def _head(self, db):
        row = db.execute("SELECT mac FROM identity WHERE id=1").fetchone()
        expected = self._mac("eeg-audit-v1")
        if not row or not hmac.compare_digest(row[0], expected):
            raise ValueError("Audit identity check failed")
        return expected

    def append(self, event: AuditEvent) -> int:
        data = asdict(event)
        data["occurred_at"] = event.occurred_at.isoformat()
        payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with closing(self._connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            seed = self._head(db)
            existing = db.execute("SELECT seq FROM events WHERE event_id=?", (event.event_id,))
            row = existing.fetchone()
            if row:
                return row[0]
            tail = db.execute("SELECT seq, mac FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            previous, mac = tail or (0, seed)
            seq = previous + 1
            db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?)",
                (seq, event.event_id, payload, self._mac(f"{seq}:{mac}:{payload}")),
            )
            return seq

    def _verify(self, db) -> AuditVerification:
        mac = self._head(db)
        seq = 1
        for actual, identity, payload, stored in db.execute(
            "SELECT seq, event_id, payload, mac FROM events ORDER BY seq"
        ):
            if actual != seq or not isinstance(stored, str) or not hmac.compare_digest(
                self._mac(f"{seq}:{mac}:{payload}"), stored
            ):
                return AuditVerification(False, seq)
            if json.loads(payload)["event_id"] != identity:
                return AuditVerification(False, seq)
            seq += 1
            mac = stored
        return AuditVerification(True)

    def verify(self) -> AuditVerification:
        try:
            with closing(self._connect()) as db:
                db.execute("BEGIN")
                return self._verify(db)
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
            return AuditVerification(False)

    def query(self, filters: dict, *, offset: int, limit: int, verify: bool = False):
        with self.query_rows(filters, offset=offset, limit=limit, verify=verify) as result:
            rows, total, first = result
            return list(rows), total, first

    @contextmanager
    def query_rows(self, filters: dict, *, offset: int, limit: int, verify: bool = False):
        conditions, parameters = [], []
        for key, value in filters.items():
            if value is None:
                continue
            if key in FILTERS:
                conditions.append(f"json_extract(payload, '$.{key}') = ?")
            elif key == "from":
                conditions.append("json_extract(payload, '$.occurred_at') >= ?")
            elif key == "to":
                conditions.append("json_extract(payload, '$.occurred_at') < ?")
            else:
                raise ValueError("Unknown audit filter")
            parameters.append(value)
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            if verify and not self._verify(db).healthy:
                raise AuditIntegrityError("Audit verification failed")
            total = db.execute(f"SELECT count(*) FROM events {where}", parameters).fetchone()[0]
            rows = db.execute(
                f"""SELECT seq, payload FROM events {where}
                    ORDER BY json_extract(payload, '$.occurred_at') DESC, seq DESC
                    LIMIT ? OFFSET ?""",
                (*parameters, limit, offset),
            )
            first = db.execute(
                "SELECT min(json_extract(payload, '$.occurred_at')) FROM events"
            ).fetchone()[0]
            yield ({"seq": seq, **json.loads(payload)} for seq, payload in rows), total, first
