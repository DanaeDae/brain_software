"""Isolated LAN listener; uses the desktop's sole converter and database."""

import hashlib
import re
import secrets
import socket
import ssl
import sys
import threading
import time
from dataclasses import dataclass
from ipaddress import IPv4Address

import uvicorn
from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.domain.exports import RUNNING_EXPORT_STATES, ExportError
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    IntegrationClient,
    IntegrationConfiguration,
)
from eeg_backend.runtime.settings import Settings

ACTIVE = ("preparing", "ready", "recording", "stopping")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue(client):
    token = secrets.token_urlsafe(32)
    client.token_hash = digest(token)
    client.token_hint = token[:6] + "…" + token[-4:]
    return token


@dataclass(frozen=True)
class Principal:
    id: int
    generation: int

    @property
    def namespace(self):
        return f"integration:{self.id}:{self.generation}"


class IntegrationService:
    def __init__(self, engine, exports, *, settings: Settings, port=8765, audit=None):
        from eeg_backend.api.integration import create_external_app

        self.engine, self.exports, self.port = engine, exports, port
        self.settings = settings
        self.audit = audit
        self.lock = threading.RLock()
        self.server = self.thread = self.socket = None
        self.status, self.error = "stopped", None
        self._address = None
        self.downloads = threading.BoundedSemaphore(2)
        self.rate_lock = threading.Lock()
        self.rate_started, self.rate_count = time.monotonic(), 0
        self.audit_times = {}
        self.app = create_external_app(self)
        self.stop_event = threading.Event()
        self.monitor = threading.Thread(target=self._monitor, daemon=True)
        self.monitor.start()

    def enabled(self):
        with Session(self.engine) as db:
            config = db.get(IntegrationConfiguration, 1)
            return bool(config and config.enabled)

    def busy(self):
        with Session(self.engine) as db:
            return (
                db.scalar(
                    select(AcquisitionSession.id)
                    .where(AcquisitionSession.state.in_(ACTIVE))
                    .limit(1)
                )
                is not None
            )

    def authenticate(self, token, *, principal=None, heavy=False):
        with Session(self.engine) as db:
            config = db.get(IntegrationConfiguration, 1)
            if not config or not config.enabled:
                raise ExportError("integration_disabled", "对接服务已关闭", 503)
            row = db.scalar(
                select(IntegrationClient).where(IntegrationClient.token_hash == digest(token))
            )
            if (
                row is None
                or not row.active
                or (row.expires_at is not None and row.expires_at <= int(time.time()))
            ):
                raise ExportError("invalid_token", "应用凭据无效或已到期", 401)
            current = Principal(row.id, row.generation)
            if principal and principal != current:
                raise ExportError("invalid_token", "应用授权已失效", 401)
        if heavy and self.busy():
            self.cancel_external()
            raise ExportError("acquisition_busy", "正在采集，请稍后重试", 409)
        return current

    def allow_request(self):
        # Global bounded window protects SQLite even for unauthenticated floods.
        with self.rate_lock:
            now = time.monotonic()
            if now - self.rate_started >= 1:
                self.rate_started, self.rate_count = now, 0
            self.rate_count += 1
            return self.rate_count <= 60

    def record_request(self, principal):
        if principal is None:
            return
        with self.rate_lock:
            key = principal.id
            now = time.monotonic()
            if now - self.audit_times.get(key, -100) < 1:
                return
            if len(self.audit_times) >= 256:
                self.audit_times.clear()
            self.audit_times[key] = now
        with Session(self.engine) as db:
            row = db.get(IntegrationClient, principal.id)
            if row:
                row.last_used_at = int(time.time())
            db.commit()

    def owned(self, principal, job_id):
        with self.exports.lock:
            job = self.exports.jobs.get(job_id)
            if job is None or job.namespace != principal.namespace:
                raise ExportError("export_not_found", "导出任务不存在或已失效", 404)
            return job

    def cancel_external(self, *, all_jobs=False):
        with self.exports.lock:
            for job in self.exports.jobs.values():
                if (
                    job.namespace.startswith("integration:")
                    and job.view.state in RUNNING_EXPORT_STATES
                ):
                    if all_jobs or self.busy() or not self._job_valid(job):
                        self.exports._terminal(job, "cancelled")

    def _job_valid(self, job):
        _, identity, generation = job.namespace.split(":")
        with Session(self.engine) as db:
            row = db.get(IntegrationClient, int(identity))
            return bool(
                self.enabled()
                and row
                and row.active
                and row.generation == int(generation)
                and (row.expires_at is None or row.expires_at > int(time.time()))
            )

    def _monitor(self):
        while not self.stop_event.wait(0.05):
            try:
                self.cancel_external()
            except Exception:
                # Fail closed on temporary database failure; never affect sampling.
                self.cancel_external(all_jobs=True)

    def view(self):
        with self.lock:
            if self.status == "running" and self.thread and not self.thread.is_alive():
                self.status, self.error = "error", "listener_stopped"
            return {
                "enabled": self.enabled(),
                "status": self.status,
                "addresses": self.addresses(),
                "error": self.error,
            }

    def addresses(self):
        with self.lock:
            return [self._address] if self.status == "running" and self._address else []

    def start(self):
        with self.lock:
            if self.server and self.thread and self.thread.is_alive():
                return
            self.error = None
            self._address = None
            try:
                bind = IPv4Address(self.settings.integration_bind)
                host = self.settings.integration_hostname or str(bind)
                label = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
                if (bind.is_unspecified or bind.is_multicast or int(bind) == 0xffffffff
                        or len(host) > 253 or not re.fullmatch(rf"{label}(?:\.{label})*", host)):
                    raise ValueError("invalid integration address")
            except ValueError:
                self.status, self.error = "error", "listener_address_invalid"
                return
            cert = self.settings.integration_tls_cert
            key = self.settings.integration_tls_key
            if not cert or not key:
                self.status, self.error = "error", "tls_unavailable"
                return
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            try:
                # A supplied callback prevents prompting for encrypted keys at startup.
                tls.load_cert_chain(cert, key, password=lambda: b"")
            except (OSError, ValueError):
                self.status, self.error = "error", "tls_unavailable"
                return
            config = uvicorn.Config(
                self.app,
                log_level="critical",
                access_log=False,
                proxy_headers=False,
                lifespan="off",
                timeout_graceful_shutdown=1,
                timeout_keep_alive=1,
            )
            # Load before binding and give Uvicorn the validated server context.
            config.load()
            config.ssl = tls
            sock = None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if sys.platform == "win32":
                    # Windows SO_REUSEADDR permits another process to hijack the address.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                else:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((str(bind), self.port))
                bound_port = sock.getsockname()[1]
                sock.listen(128)
                sock.setblocking(False)
                server = uvicorn.Server(config)
                thread = threading.Thread(
                    target=server.run, kwargs={"sockets": [sock]}, daemon=True
                )
                self.server, self.thread, self.socket = server, thread, sock
                thread.start()
                deadline = time.monotonic() + 3
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.01)
                if not server.started:
                    raise OSError("listener failed")
                self._address = f"https://{host}:{bound_port}/integration/v1"
                self.status = "running"
            except OSError:
                if self.server:
                    self.server.should_exit = True
                if self.thread:
                    self.thread.join(2)
                if sock:
                    sock.close()
                if not self.thread or not self.thread.is_alive():
                    self.server = self.thread = self.socket = None
                self.status, self.error = "error", "port_unavailable"

    def stop(self):
        with self.lock:
            self.cancel_external(all_jobs=True)
            if self.server:
                self.server.should_exit = True
            if self.thread:
                self.thread.join(3)
                if self.thread.is_alive():
                    self.server.force_exit = True
                    self.thread.join(2)
                if self.thread.is_alive():
                    self.status, self.error = "error", "listener_stopping"
                    return
            if self.socket:
                self.socket.close()
            self.server = self.thread = self.socket = None
            self._address = None
            self.status, self.error = "stopped", None

    def shutdown(self):
        self.stop_event.set()
        self.stop()
        self.monitor.join(2)
