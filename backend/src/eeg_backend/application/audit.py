"""Capture audit outcomes without waiting on audit storage."""

from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import ip_address
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from eeg_backend.domain.audit import AuditEvent


@dataclass(frozen=True)
class AuditStatus:
    state: str
    affected_from: str | None
    missing_count: int


class AuditService:
    def __init__(self, open_store, *, capacity=1024, retry_seconds=1, verify_seconds=300):
        self.open_store = open_store
        self.run_id = uuid4().hex
        self.retry_seconds = retry_seconds
        self.verify_seconds = verify_seconds
        self.queue = Queue(maxsize=capacity)
        self.lock = Lock()
        self.stopped = Event()
        self.store = None
        self.state = "starting"
        self.affected_from = None
        self.missing_count = 0
        self.writer = Thread(target=self._run, daemon=True, name="audit-writer")
        self.writer.start()

    def status(self) -> AuditStatus:
        with self.lock:
            return AuditStatus(self.state, self.affected_from, self.missing_count)

    def _state(self, state, occurred_at=None, *, missing=False):
        with self.lock:
            if state != "ready" and not self.affected_from:
                self.affected_from = (occurred_at or datetime.now(UTC)).isoformat()
            self.state = state
            self.missing_count += int(missing)

    def record(self, event: AuditEvent) -> None:
        try:
            self.queue.put_nowait(event)
        except Full:
            self._state("degraded", event.occurred_at, missing=True)

    def _run(self):
        pending = None
        interrupted = False
        reported_missing = 0
        next_check = 0
        while not self.stopped.is_set() or pending is not None or not self.queue.empty():
            try:
                store = self.store
                if store is None or monotonic() >= next_check:
                    store = store or self.open_store()
                    if not store.verify().healthy:
                        self.invalidate()
                        interrupted = True
                        if self.stopped.wait(self.retry_seconds):
                            return
                        continue
                    self.store = store
                    next_check = monotonic() + self.verify_seconds
                    self._state("ready")
                if interrupted:
                    store.append(self._system_event("audit.recovered", "success"))
                    interrupted = False
                missing = self.status().missing_count
                if missing > reported_missing:
                    store.append(self._system_event(
                        "audit.gap", "unknown", f"unrecorded_{missing - reported_missing}",
                    ))
                    reported_missing = missing
                if pending is None:
                    pending = self.queue.get(timeout=0.2)
                if self.store is not store:
                    continue
                store.append(pending)
                pending = None
                if self.store is store:
                    self._state("ready")
            except Empty:
                continue
            except Exception:
                self.store = None
                self._state("unavailable", pending.occurred_at if pending else None)
                interrupted = True
                if self.stopped.wait(self.retry_seconds):
                    return

    @staticmethod
    def _system_event(action, result, reason=""):
        return AuditEvent(
            uuid4().hex, datetime.now(UTC), "system", "", "local", action, "audit", "",
            result, reason,
        )

    def verify(self):
        store = self.store
        result = store.verify() if store else None
        if result is not None and not result.healthy:
            self.invalidate()
        return result

    def invalidate(self):
        self.store = None
        self._state("integrity_failed")

    def close(self):
        self.stopped.set()
        self.writer.join(timeout=2)


def audit_event(
    service, action, object_type, object_id="", *, actor_type="system", actor="",
    source="local", result="success", reason="", operation_id="", event_id=None,
):
    if service is not None:
        event = AuditEvent(
            event_id=event_id or uuid4().hex, occurred_at=datetime.now(UTC),
            actor_type=actor_type, actor=str(actor), source=source, action=action,
            object_type=object_type, object_id=str(object_id), result=result,
            reason=reason, operation_id=operation_id,
        )
        service.record(event)


def audit_source(scope):
    client = scope.get("client")
    try:
        address = ip_address(client[0]) if client else None
    except ValueError:
        address = None
    return "unknown" if address is None else "local" if address.is_loopback else str(address)
