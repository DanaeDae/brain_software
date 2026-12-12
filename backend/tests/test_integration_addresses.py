# ruff: noqa: F811
import socket

import pytest
from test_integration import api, integration_tls, setup  # noqa: F401

BASE = "/api/admin/integration"


def test_service_binds_only_to_the_configured_address_and_publishes_https(api, tmp_path):
    client, app, _, _ = api
    service = app.state.integration
    service.port = 0
    service.settings = integration_tls(service.settings, tmp_path).model_copy(update={
        "integration_bind": "127.0.0.1",
        "integration_hostname": "localhost",
    })
    state = client.put(BASE + "/config", json={"enabled": True}).json()
    assert state["status"] == "running", state
    host, port = service.socket.getsockname()
    assert host == "127.0.0.1"
    assert state["addresses"] == [f"https://localhost:{port}/integration/v1"]
    assert client.get(BASE + "/documentation").json()["base_url"] == state["addresses"][0]


@pytest.mark.parametrize("bind", ["0.0.0.0", "255.255.255.255", "224.0.0.1", "localhost"])
def test_interface_must_be_a_specific_unicast_ipv4(api, tmp_path, bind):
    client, app, _, _ = api
    service = app.state.integration
    service.settings = integration_tls(service.settings, tmp_path).model_copy(
        update={"integration_bind": bind}
    )
    state = client.put(BASE + "/config", json={"enabled": True}).json()
    assert state["status"] == "error" and state["error"] == "listener_address_invalid"
    assert state["addresses"] == [] and service.socket is None


def test_certificate_load_error_keeps_port_closed(api, tmp_path):
    client, app, _, _ = api
    service = app.state.integration
    service.settings = integration_tls(service.settings, tmp_path)
    service.settings.integration_tls_key.write_bytes(b"invalid PEM")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        service.port = reservation.getsockname()[1]
    state = client.put(BASE + "/config", json={"enabled": True}).json()
    assert state["status"] == "error" and state["error"] == "tls_unavailable"
    assert state["addresses"] == [] and service.socket is None
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(("127.0.0.1", service.port)) != 0
