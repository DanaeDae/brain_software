import hashlib
import socket
import ssl
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_acquisition_sessions import setup  # noqa: F401

from eeg_backend.infrastructure.persistence.models import User
from eeg_backend.main import create_app

HEADERS = {"X-EEG-Client": "desktop"}
BASE = "/api/admin/integration"


def integration_tls(settings, directory):
    key = ec.generate_private_key(ec.SECP256R1())
    identity = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Integration test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(identity)
        .issuer_name(identity)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.IPAddress(IPv4Address("127.0.0.1")), x509.DNSName("localhost"),
            ]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = directory / "integration.pem", directory / "integration-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    return settings.model_copy(update={
        "integration_tls_cert": cert_path,
        "integration_tls_key": key_path,
    })


@pytest.fixture
def api(setup):  # noqa: F811
    manager, request, engine, settings = setup
    with Session(engine) as db:
        db.get(User, 1).role = "admin"
        db.commit()
    app = create_app(settings)
    with TestClient(app, headers=HEADERS) as client:
        client.post("/api/auth/login", json={"username": "demo", "password": "Demo123456"})
        yield client, app, manager, request


def enable_database(service):
    from eeg_backend.infrastructure.persistence.models import IntegrationConfiguration

    with Session(service.engine) as db:
        db.get(IntegrationConfiguration, 1).enabled = True
        db.commit()


def credential(client):
    response = client.post(BASE + "/clients", json={"name": "Research"})
    assert response.status_code == 201, response.text
    return response.json()


def test_admin_contract_and_hash_only(api):
    client, app, _, _ = api
    assert client.get(BASE + "/config").json() == {
        "enabled": False,
        "status": "stopped",
        "addresses": [],
        "error": None,
    }
    item = credential(client)
    assert "owner_id" not in item and "owner_username" not in item
    from eeg_backend.infrastructure.persistence.models import IntegrationClient

    with Session(app.state.engine) as db:
        row = db.get(IntegrationClient, item["id"])
        assert row.token_hash == hashlib.sha256(item["token"].encode()).hexdigest()
        assert item["token"] not in str(row.__dict__)
    listing = client.get(BASE + "/clients").json()[0]
    assert "token" not in listing
    assert "owner_id" not in listing and "owner_username" not in listing
    assert (
        client.post(BASE + "/clients", json={"name": "obsolete", "owner_id": 1}).status_code == 422
    )
    updated = client.put(BASE + f"/clients/{item['id']}", json={"name": "Renamed"})
    assert updated.status_code == 200
    assert "owner_id" not in updated.json() and "owner_username" not in updated.json()
    client.cookies.clear()
    assert client.get(BASE + "/clients").status_code == 401
    assert (
        client.get(
            BASE + "/config", headers={"Authorization": "Bearer " + item["token"]}
        ).status_code
        == 401
    )


def test_switch_without_tls_configuration_leaves_listener_closed(api):
    client, app, _, _ = api
    service = app.state.integration
    service.port = 0
    state = client.put(BASE + "/config", json={"enabled": True}).json()
    assert state == {
        "enabled": True,
        "status": "error",
        "addresses": [],
        "error": "tls_unavailable",
    }
    assert service.socket is None
    assert client.get("/api/health").status_code == 200
    assert client.get(BASE + "/documentation").json()["base_url"].startswith("https://")


def test_response_releases_if_disconnected_before_stream():
    import asyncio

    from eeg_backend.api.integration import IntegrationFileResponse

    released = []
    response = IntegrationFileResponse(iter([b"data"]), release=lambda: released.append(True))

    async def send(_):
        raise OSError("disconnected")

    async def receive():
        return {"type": "http.request"}

    from starlette.requests import ClientDisconnect

    with pytest.raises(ClientDisconnect):
        asyncio.run(
            response(
                {
                    "type": "http",
                    "method": "GET",
                    "headers": [],
                    "extensions": {},
                    "asgi": {"spec_version": "2.4"},
                },
                receive,
                send,
            )
        )
    assert released == [True]


def test_persisted_restart_with_open_keepalive(api, tmp_path):
    import httpx2

    from eeg_backend.application.integration import IntegrationService

    client, app, _, _ = api
    service = app.state.integration
    service.settings = integration_tls(service.settings, tmp_path)
    # Let the listener bind an ephemeral port directly instead of releasing a reservation.
    service.port = 0
    item = credential(client)
    enabled = client.put(BASE + "/config", json={"enabled": True}).json()
    assert enabled["status"] == "running", enabled
    port = service.socket.getsockname()[1]
    trust = ssl.create_default_context(cafile=str(service.settings.integration_tls_cert))
    with httpx2.Client(trust_env=False, verify=trust) as external:
        url = f"https://127.0.0.1:{port}/integration/v1/files?examination_code=missing&format=edf"
        assert (
            external.get(url, headers={"Authorization": "Bearer " + item["token"]}).status_code
            == 404
        )
        service.stop()
        assert service.status == "stopped"
        restarted = IntegrationService(
            service.engine, service.exports, port=port, settings=service.settings,
        )
        try:
            assert restarted.enabled()
            restarted.start()
            assert restarted.view()["status"] == "running"
            assert (
                external.get(url, headers={"Authorization": "Bearer " + item["token"]}).status_code
                == 404
            )
            restarted.stop()
            restarted.start()
            assert restarted.view()["status"] == "running"
        finally:
            restarted.shutdown()


def test_listener_can_rebind_after_server_closes_tls_keepalive(api, tmp_path):
    client, app, _, _ = api
    service = app.state.integration
    service.settings = integration_tls(service.settings, tmp_path)
    service.port = 0
    enabled = client.put(BASE + "/config", json={"enabled": True}).json()
    assert enabled["status"] == "running", enabled
    port = service.socket.getsockname()[1]
    trust = ssl.create_default_context(cafile=str(service.settings.integration_tls_cert))
    with socket.create_connection(("127.0.0.1", port), timeout=2) as raw:
        with trust.wrap_socket(raw, server_hostname="127.0.0.1") as connection:
            connection.sendall(b"GET /api/health HTTP/1.1\r\nHost: localhost\r\n\r\n")
            assert b"404" in connection.recv(4096)
            service.stop()
            while connection.recv(4096):
                pass
            service.port = port
            service.start()
            assert service.view()["status"] == "running"
