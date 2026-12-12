import json
import subprocess
from types import SimpleNamespace

from test_system_controls import client  # noqa: F401

from eeg_backend.platform.windows import system_information as module


def test_information_requires_login(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module.sys, "platform", "linux")
    response = client.get('/api/system/controls/information')
    assert response.status_code == 200
    assert response.json()['cpu'] is None
    client.post('/api/auth/logout')
    assert client.get('/api/system/controls/information').status_code == 401


def test_windows_inventory_preserves_network_pairing(monkeypatch):
    monkeypatch.setattr(module.sys, 'platform', 'win32')
    monkeypatch.setattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    def run(args, **kwargs):
        assert kwargs['timeout'] == 20
        assert kwargs['creationflags'] == 0x08000000
        return SimpleNamespace(stdout=json.dumps({
            'cpu': '测试 CPU', 'memory_bytes': 16 * 1024 ** 3,
            'resolution': '1920 × 1080', 'operating_system': 'Windows 11 64-bit',
            'computer_name': 'TEST-PC',
            'networks': [{'name': 'Ethernet', 'addresses': ['10.0.0.2'], 'mac': 'AA-BB'},
                         {'name': 'Wi-Fi', 'addresses': ['10.0.1.2'], 'mac': 'CC-DD'}],
        }))
    monkeypatch.setattr(module.subprocess, 'run', run)
    data = module.read_system_information()
    assert data.cpu == '测试 CPU'
    assert data.networks[1].addresses == ['10.0.1.2']
    assert data.networks[1].mac == 'CC-DD'


def test_read_timeout_has_no_fake_values(monkeypatch):
    monkeypatch.setattr(module.sys, 'platform', 'win32')
    monkeypatch.setattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('powershell', 20)
    monkeypatch.setattr(module.subprocess, 'run', timeout)
    data = module.read_system_information()
    assert data.cpu is None
    assert data.networks == []
    assert data.reason
