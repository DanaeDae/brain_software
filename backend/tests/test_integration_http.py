"""HTTPS acceptance over a real listener with isolated workstation data."""

import hashlib
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from functools import partial

import httpx2 as httpx
import pyedflib
import pytest
import uvicorn
from playback_fixture import CONFIGURATIONS, seed_playback_examinations
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_integration import integration_tls

from eeg_backend import main
from eeg_backend.application.auth import create_user
from eeg_backend.application.integration import IntegrationService
from eeg_backend.application.integration_documentation import documentation
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import User
from eeg_backend.runtime.settings import Settings

ADMIN = "/api/admin/integration"
PUBLIC = "/integration/v1"


def test_real_https_switch_global_tokens_edf_bdf_download_and_revocation(tmp_path, monkeypatch):
    settings = integration_tls(Settings(data_dir=tmp_path), tmp_path)
    trust = ssl.create_default_context(cafile=str(settings.integration_tls_cert))
    initialize_database(settings)
    create_user(settings, "integrationadmin", "Admin123456")
    create_user(settings, "otherdoctor", "Doctor123456")
    engine = build_engine(settings)
    with Session(engine) as db:
        admin = db.scalar(select(User).where(User.username == "integrationadmin"))
        admin.role = "admin"
        db.commit()
    for username in ("integrationadmin", "otherdoctor"):
        assert seed_playback_examinations(
            settings, username, configurations=CONFIGURATIONS[:1],
        ) == 1
    # A local account being disabled must not constrain globally authorized applications.
    with Session(engine) as db:
        db.scalar(select(User).where(User.username == "otherdoctor")).is_active = False
        db.commit()
    engine.dispose()

    with socket.socket() as public_reservation:
        public_reservation.bind(("127.0.0.1", 0))
        public_port = public_reservation.getsockname()[1]
    monkeypatch.setattr(main, "IntegrationService", partial(IntegrationService, port=public_port))
    app = main.create_app(settings)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    admin_port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started
    try:
        with (
            httpx.Client(
                base_url=f"http://127.0.0.1:{admin_port}",
                headers={"X-EEG-Client": "desktop"},
                trust_env=False,
                timeout=15,
            ) as admin,
            httpx.Client(
                base_url=f"https://127.0.0.1:{public_port}", verify=trust,
                trust_env=False, timeout=15,
            ) as external,
        ):
            login = admin.post(
                "/api/auth/login", json={"username": "integrationadmin", "password": "Admin123456"}
            )
            assert login.status_code == 200
            assert admin.get(ADMIN + "/config").json()["status"] == "stopped"
            with socket.socket() as probe:
                probe.settimeout(1)
                assert probe.connect_ex(("127.0.0.1", public_port)) != 0
            created = admin.post(ADMIN + "/clients", json={"name": "HTTPS acceptance"})
            assert created.status_code == 201
            application = created.json()
            assert "owner_id" not in application and "owner_username" not in application
            authorization = {"Authorization": "Bearer " + application["token"]}
            enabled = admin.put(ADMIN + "/config", json={"enabled": True})
            assert enabled.status_code == 200 and enabled.json()["status"] == "running"
            public_base = f"https://127.0.0.1:{public_port}"
            assert enabled.json()["addresses"] == [public_base + PUBLIC]
            with httpx.Client(trust_env=False, timeout=3) as probe:
                with pytest.raises(httpx.TransportError):
                    probe.get(f"http://127.0.0.1:{public_port}/api/health")
                with pytest.raises(httpx.ConnectError):
                    probe.get(public_base + "/api/health")
            params = {"examination_code": "SIMPLAY-2-01", "format": "edf"}
            url = PUBLIC + "/files"
            assert external.get(url, params=params).status_code == 401
            assert (
                external.get(
                    url, params=params, headers={"Authorization": "Bearer invalid"}
                ).status_code
                == 401
            )
            assert external.get("/api/health", headers=authorization).status_code == 404
            assert external.get(PUBLIC + "/examinations", headers=authorization).status_code == 404
            for format_name in ("edf", "bdf"):
                params["format"] = format_name
                deadline = time.monotonic() + 10
                while True:
                    download = external.get(url, params=params, headers=authorization)
                    if download.status_code != 409 or download.json().get("code") != "export_busy":
                        break
                    assert time.monotonic() < deadline
                    time.sleep(0.1)
                assert download.status_code == 200, download.text
                path = tmp_path / ("download." + format_name)
                path.write_bytes(download.content)
                assert len(download.content) == int(download.headers["content-length"])
                assert (
                    hashlib.sha256(download.content).hexdigest()
                    == download.headers["x-checksum-sha256"]
                )
                with pyedflib.EdfReader(str(path)) as reader:
                    assert reader.signals_in_file == 8
                    assert reader.getSampleFrequency(0) == 250
                    assert reader.getNSamples().tolist() == [90 * 250] * 8
                rotated = admin.post(ADMIN + f"/clients/{application['id']}/rotate")
                assert rotated.status_code == 200
                assert external.get(url, params=params, headers=authorization).status_code == 401
                authorization = {"Authorization": "Bearer " + rotated.json()["token"]}
            # Execute the exact published Python example against the TCP listener.
            service = app.state.integration
            deadline = time.monotonic() + 5
            while service.exports.active is not None:
                assert time.monotonic() < deadline
                time.sleep(0.02)
            sample = documentation(public_base + PUBLIC)
            code = sample["examples"][0]["code"]
            code = code.replace("YOUR_TOKEN", authorization["Authorization"][7:])
            code = code.replace("YOUR_EXAMINATION_CODE", "SIMPLAY-2-01")
            script = tmp_path / "download_example.py"
            script.write_text(code)
            result = subprocess.run(
                [sys.executable, str(script)], cwd=tmp_path,
                capture_output=True, text=True, timeout=30,
                env={**os.environ, "SSL_CERT_FILE": str(settings.integration_tls_cert)},
            )
            assert result.returncode == 0, result.stderr
            assert not (tmp_path / "record.edf.part").exists()
            with pyedflib.EdfReader(str(tmp_path / "record.edf")) as reader:
                assert reader.signals_in_file == 8
                assert reader.getNSamples().tolist() == [90 * 250] * 8
            # A real TCP disconnect during preparation must cancel only this call.
            entered, cancelled = threading.Event(), threading.Event()
            service = app.state.integration
            original_get, original_cancel = service.exports.get, service.exports.cancel
            deadline = time.monotonic() + 5
            while service.exports.active is not None:
                assert time.monotonic() < deadline
                time.sleep(0.02)

            def waiting(*args, **kwargs):
                value = original_get(*args, **kwargs)
                entered.set()
                return value.model_copy(update={"state": "validating"})

            def cancel(*args, **kwargs):
                cancelled.set()
                return original_cancel(*args, **kwargs)

            with monkeypatch.context() as patch:
                patch.setattr(service.exports, "get", waiting)
                patch.setattr(service.exports, "cancel", cancel)
                with socket.create_connection(("127.0.0.1", public_port), timeout=3) as raw:
                    with trust.wrap_socket(raw, server_hostname="127.0.0.1") as connection:
                        connection.sendall(
                            (
                                "GET /integration/v1/files?examination_code=SIMPLAY-2-01"
                                "&format=edf HTTP/1.1\r\n"
                                "Host: localhost\r\nAuthorization: "
                                + authorization["Authorization"]
                                + "\r\nConnection: close\r\n\r\n"
                            ).encode()
                        )
                        assert entered.wait(5)
                assert cancelled.wait(3), "disconnected file request was not cancelled"
            deadline = time.monotonic() + 3
            while not service.downloads.acquire(False):
                assert time.monotonic() < deadline
                time.sleep(0.02)
            service.downloads.release()
            disabled = admin.put(
                ADMIN + f"/clients/{application['id']}/active", json={"active": False}
            )
            assert disabled.status_code == 200
            assert external.get(url, params=params, headers=authorization).status_code == 401
            assert (
                admin.put(ADMIN + "/config", json={"enabled": False}).json()["status"] == "stopped"
            )
            with socket.socket() as probe:
                probe.settimeout(1)
                assert probe.connect_ex(("127.0.0.1", public_port)) != 0
    finally:
        server.should_exit = True
        thread.join(10)
        listener.close()
    assert not thread.is_alive()
