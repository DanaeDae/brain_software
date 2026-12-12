"""Aggregate actionable workstation faults independently of the audit database."""

import json
import os
import sqlite3
from contextlib import closing, suppress
from datetime import UTC, datetime
from shutil import disk_usage
from threading import Event, RLock, Thread
from uuid import uuid4

import psutil

from eeg_backend.application.diagnostics import MAX_LINE_BYTES, open_regular, parse_event
from eeg_backend.infrastructure.persistence.audit_store import audit_directory
from eeg_backend.runtime.diagnostics import log_files

SERVICE_EVENTS = {
    "backend_exited": True,
    "backend_spawn_failed": True,
    "backend_connect_failed": True,
    "client_start_failed": True,
    "backend_start_failed": True,
    "backend_connected": False,
}
DISK_WARNING_BYTES = 2 * 1024**3
DISK_WRITE_FAILED = "disk_write_failed"


class AdminMessages:
    def __init__(self, path, *, clock=lambda: datetime.now(UTC)):
        self.path, self.clock = path, clock
        self.lock = RLock()
        self.messages = {}
        self.active = {}
        self.latest_service = ""
        self.service_offsets = {}
        self.dirty = set()
        self.stopped = Event()
        self.worker = None
        with suppress(OSError, sqlite3.Error, ValueError):
            with closing(self._open()) as db:
                for identity, payload in db.execute("SELECT id, payload FROM messages"):
                    row = parse_message(identity, payload)
                    if row is None:
                        continue
                    self.messages[identity] = row
                    if row["active"]:
                        self.active[row["kind"], row["resource"]] = identity
                    if row["kind"] == "service":
                        self.latest_service = max(
                            self.latest_service, row["last_at"], row["resolved_at"] or "",
                        )

    def _open(self):
        db = sqlite3.connect(self.path, timeout=0.15)
        try:
            db.execute("CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, payload TEXT)")
        except sqlite3.Error:
            db.close()
            raise
        return db

    def flush(self):
        with self.lock:
            dirty = {identity: self.messages[identity].copy() for identity in self.dirty}
        if not dirty:
            return
        with suppress(OSError, sqlite3.Error):
            with closing(self._open()) as db, db:
                db.executemany(
                    "INSERT INTO messages VALUES (?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                    ((key, json.dumps(row)) for key, row in dirty.items()),
                )
            with self.lock:
                self.dirty.difference_update(
                    key for key, row in dirty.items() if row == self.messages[key]
                )

    def observe(self, kind, resource, active, *, occurred_at=None, **details):
        now = occurred_at or self.clock().isoformat()
        with self.lock:
            key = kind, resource
            identity = self.active.get(key)
            if identity is not None:
                row = self.messages[identity]
                if active:
                    row.update(last_at=now, count=row["count"] + 1, details=details)
                else:
                    row.update(active=False, resolved_at=now)
                    del self.active[key]
            elif active:
                identity = uuid4().hex
                self.active[key] = identity
                self.messages[identity] = dict(
                    id=identity, kind=kind, resource=resource, active=True, read=False,
                    first_at=now, last_at=now, resolved_at=None, count=1, details=details,
                )
            if identity is not None:
                self.dirty.add(identity)
        if self.worker is None:
            self.flush()

    def page(self, *, page, page_size, active_only=False, active=None, read=None, kind=None):
        with self.lock:
            rows = sorted(self.messages.values(), key=lambda row: row["last_at"], reverse=True)
            unread = sum(not row["read"] for row in rows)
            rows = [
                row for row in rows
                if (not active_only or row["active"])
                and (active is None or row["active"] is active)
                and (read is None or row["read"] is read)
                and (kind is None or row["kind"] == kind)
            ]
            start = (page - 1) * page_size
            return {"items": [row.copy() for row in rows[start:start + page_size]],
                    "total": len(rows), "unread": unread}

    def mark_read(self, identity):
        with self.lock:
            row = self.messages.get(identity)
            if row is None:
                return False
            if not row["read"]:
                row["read"] = True
                self.dirty.add(identity)
        if self.worker is None:
            self.flush()
        return True

    def start(self, settings, audit, *, warning_bytes=DISK_WARNING_BYTES, diagnostics=None):
        self.worker = Thread(
            target=self._monitor, args=(settings, audit, warning_bytes, diagnostics),
            daemon=True, name="admin-messages",
        )
        self.worker.start()

    def close(self):
        self.stopped.set()
        if self.worker:
            self.worker.join(timeout=2)

    def _monitor(self, settings, audit, warning_bytes, diagnostics=None):
        process = None
        if diagnostics is not None:
            with suppress(psutil.Error, OSError):
                process = psutil.Process()
                process.cpu_percent()  # Seed the interval before the first reported CPU value.
        cycles = 0
        while not self.stopped.is_set():
            state = audit.status()
            with self.lock:
                previous_id = self.active.get(("audit", "audit"))
                previous = self.messages.get(previous_id) if previous_id else None
            if previous and state.state == "ready" and previous["details"].get(
                "service_run"
            ) != audit.run_id:
                self.observe(
                    "audit_gap", "audit", True,
                    affected_from=previous["details"].get("affected_from"),
                )
            if state.state != "starting":
                self.observe(
                    "audit", "audit", state.state != "ready",
                    state=state.state, affected_from=state.affected_from, service_run=audit.run_id,
                )
            if state.missing_count:
                self.observe("audit_gap", "audit", True, missing_count=state.missing_count,
                             affected_from=state.affected_from)
            if cycles % 5 == 0:
                available = self._check_disks(settings, warning_bytes)
                if diagnostics is not None and cycles and cycles % 30 == 0:
                    fields = {"process_role": "backend", "disk_free_bytes": available}
                    if process is not None:
                        with suppress(psutil.Error, OSError):
                            fields["rss_bytes"] = process.memory_info().rss
                        with suppress(psutil.Error, OSError):
                            fields["cpu_percent"] = round(process.cpu_percent())
                    diagnostics.record("backend_resources", **fields)
                self._read_service_events(settings.database_path.parent / "logs")
            self.flush()
            cycles += 1
            self.stopped.wait(2)
        self.flush()

    def _check_disks(self, settings, warning_bytes):
        data_available = None
        seen = set()
        paths = [("data", settings.database_path.parent)]
        with suppress(OSError):
            paths.append(("audit", audit_directory(settings)))
        for resource, path in paths:
            with suppress(OSError):
                device = path.drive.lower() if os.name == "nt" else path.stat().st_dev
                if device in seen:
                    continue
                seen.add(device)
                available = disk_usage(path).free
                if resource == "data":
                    data_available = available
                self.observe("disk_full", resource, available == 0, available_bytes=available)
                self.observe("disk_low", resource, 0 < available < warning_bytes,
                             available_bytes=available)
        return data_available

    def _read_service_events(self, directory):
        found = {}
        offsets = {}
        for source in ("client", "backend"):
            with suppress(OSError):
                for path, _, _, size in log_files(directory, source):
                    offset = self.service_offsets.get(path, 0)
                    if offset == size:
                        offsets[path] = offset
                        continue
                    with open_regular(path) as stream:
                        stream.seek(offset if offset < size else 0)
                        while line := stream.readline(MAX_LINE_BYTES + 1):
                            if not line.endswith(b"\n") and len(line) <= MAX_LINE_BYTES:
                                break  # A writer may still be appending this record.
                            offsets[path] = stream.tell()
                            if len(line) > MAX_LINE_BYTES:
                                continue
                            try:
                                time, event = parse_event(line, source)
                            except (ValueError, TypeError, KeyError, AttributeError):
                                continue
                            code = event["event_code"]
                            if code not in SERVICE_EVENTS:
                                continue
                            timestamp = time.astimezone(UTC).isoformat()
                            if timestamp > self.latest_service:
                                found[timestamp] = code
        for time, code in sorted(found.items()):
            self.observe("service", "python", SERVICE_EVENTS[code],
                         occurred_at=time, event=code)
            self.latest_service = time
        self.service_offsets = offsets


def parse_message(identity, payload):
    try:
        row = json.loads(payload)
        if not isinstance(row, dict) or row.get("id") != identity:
            return None
        if row.get("kind") not in {
            "disk_low", "disk_full", DISK_WRITE_FAILED, "service", "audit", "audit_gap",
        } or row.get("resource") not in {"data", "audit", "python"}:
            return None
        if type(row.get("active")) is not bool or type(row.get("read")) is not bool:
            return None
        for key in ("first_at", "last_at", "resolved_at"):
            if key == "resolved_at" and row.get(key) is None:
                continue
            if datetime.fromisoformat(row[key]).utcoffset() is None:
                return None
        if type(row.get("count")) is not int or row["count"] < 1:
            return None
        details = row.get("details")
        if not isinstance(details, dict):
            return None
        safe = {}
        for key in ("available_bytes", "missing_count"):
            if type(details.get(key)) is int and details[key] >= 0:
                safe[key] = details[key]
        if details.get("event") in SERVICE_EVENTS:
            safe["event"] = details["event"]
        service_run = details.get("service_run")
        if isinstance(service_run, str) and len(service_run) == 32 and service_run.isalnum():
            safe["service_run"] = service_run
        if details.get("state") in {
            "ready", "starting", "degraded", "unavailable", "integrity_failed",
        }:
            safe["state"] = details["state"]
        affected_from = details.get("affected_from")
        if affected_from and datetime.fromisoformat(affected_from).utcoffset() is not None:
            safe["affected_from"] = affected_from
        return {key: row[key] for key in (
            "id", "kind", "resource", "active", "read", "first_at", "last_at",
            "resolved_at", "count",
        )} | {"details": safe}
    except (ValueError, TypeError, KeyError):
        return None
