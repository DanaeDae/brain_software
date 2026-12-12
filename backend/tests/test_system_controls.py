import pytest
from fastapi.testclient import TestClient

from eeg_backend.application.auth import create_user
from eeg_backend.infrastructure.persistence.database import initialize_database
from eeg_backend.main import create_app
from eeg_backend.runtime.settings import Settings

HEADERS = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}


@pytest.fixture
def client(tmp_path):
    config = Settings(data_dir=tmp_path)
    initialize_database(config)
    create_user(config, "demo", "Demo123456")
    with TestClient(create_app(config), headers=HEADERS) as client:
        assert (
            client.post(
                "/api/auth/login", json={"username": "demo", "password": "Demo123456"}
            ).status_code
            == 200
        )
        yield client


def test_controls_report_unsupported_platform_without_fake_values(client):
    import sys

    if sys.platform == "win32":
        pytest.skip("Non-Windows platform contract")
    response = client.get("/api/system/controls")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["volume"]["supported"] is False
    assert data["volume"]["value"] is None
    assert data["volume"]["muted"] is None
    assert data["displays"] == []
    assert "Windows" in data["brightness_reason"]
    assert (
        client.put(
            "/api/system/controls/volume", json={"value": 50, "device_id": "speaker"}
        ).status_code
        == 409
    )
    assert (
        client.put(
            "/api/system/controls/brightness", json={"value": 50, "display_id": "display"}
        ).status_code
        == 409
    )


def test_controls_require_authentication_and_source(client):
    assert client.get("/api/system/controls").status_code == 200
    assert (
        client.put(
            "/api/system/controls/volume",
            json={"value": 50, "device_id": "speaker"},
            headers={"Origin": "https://untrusted.example"},
        ).status_code
        == 403
    )
    client.cookies.clear()
    assert client.get("/api/system/controls").status_code == 401
    assert (
        client.put(
            "/api/system/controls/volume", json={"value": 50, "device_id": "speaker"}
        ).status_code
        == 401
    )


@pytest.mark.parametrize("value", [-1, 101, True, 1.5, "50"])
def test_controls_reject_invalid_percentages(client, value):
    assert (
        client.put(
            "/api/system/controls/volume", json={"value": value, "device_id": "speaker"}
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/system/controls/brightness", json={"value": value, "display_id": "monitor"}
        ).status_code
        == 422
    )


def test_api_uses_actual_readback_and_separates_hardware_failures(client):
    from eeg_backend.application.system_controls import SystemControls
    from eeg_backend.domain.system_controls import ControlsState, DisplayState, VolumeState

    class Hardware:
        def read(self):
            return ControlsState(
                platform="win32",
                volume=VolumeState(
                    supported=True, value=40, muted=True, device_id="speaker", device_name="扬声器"
                ),
                displays=[DisplayState(id="panel", name="内置屏幕", supported=True, value=60)],
            )

        def set_volume(self, value, device_id):
            return VolumeState(
                supported=True, value=49, muted=True, device_id=device_id, device_name="扬声器"
            )

        def set_brightness(self, value, display_id):
            return DisplayState(id=display_id, name="内置屏幕", supported=True, value=70)

    client.app.state.system_controls = SystemControls(Hardware())
    assert client.get("/api/system/controls").json()["volume"]["muted"] is True
    volume = client.put("/api/system/controls/volume", json={"value": 50, "device_id": "speaker"})
    assert volume.status_code == 200
    assert volume.json()["value"] == 49
    assert volume.json()["muted"] is True
    brightness = client.put(
        "/api/system/controls/brightness", json={"value": 71, "display_id": "panel"}
    )
    assert brightness.status_code == 200
    assert brightness.json()["value"] == 70


def test_slow_hardware_is_bounded_and_blocks_overlapping_writes():
    import asyncio
    import threading

    from eeg_backend.application.system_controls import SystemControls
    from eeg_backend.domain.system_controls import SystemControlError

    gate = threading.Event()

    class Hardware:
        def read(self):
            gate.wait(2)
            return "finished"

    async def exercise():
        service = SystemControls(Hardware(), timeout=0.02)
        try:
            with pytest.raises(SystemControlError, match="超时"):
                await service.call("read")
            with pytest.raises(SystemControlError, match="正在执行"):
                await service.call("read")
        finally:
            gate.set()

    asyncio.run(exercise())


def test_windows_adapter_targets_one_display_and_keeps_mute():
    from contextlib import nullcontext

    from eeg_backend.platform.windows.system_controls import WindowsControls

    class Endpoint:
        level = 0.4

        def GetMasterVolumeLevelScalar(self):
            return self.level

        def GetMute(self):
            return True

        def SetMasterVolumeLevelScalar(self, value, context):
            self.level = value

    endpoint = Endpoint()

    class Speaker:
        id = "speaker"
        FriendlyName = "扬声器"
        EndpointVolume = endpoint

    class Audio:
        @staticmethod
        def GetSpeakers():
            return Speaker()

    class Method:
        values = [60, 80]

        @classmethod
        def get_brightness(cls, display):
            return [cls.values[display]]

        @classmethod
        def set_brightness(cls, value, display):
            cls.values[display] = value - 1

    class Brightness:
        @staticmethod
        def list_monitors_info(allow_duplicates):
            return [
                dict(
                    name="屏幕",
                    serial=f"serial-{i}",
                    uid=str(i),
                    edid=f"edid-{i}",
                    method=Method,
                    index=i,
                )
                for i in range(2)
            ]

    from contextlib import contextmanager

    @contextmanager
    def bind(info):
        class Target:
            def read(self):
                return Method.get_brightness(info["index"])[0]

            def write(self, value):
                Method.set_brightness(value, info["index"])

        yield Target()

    adapter = WindowsControls(Audio, Brightness, nullcontext, bind_target=bind)
    state = adapter.read()
    assert [d.value for d in state.displays] == [60, 80]
    target = state.displays[1].id
    result = adapter.set_brightness(70, target)
    assert result.value == 69
    assert adapter.read().displays[0].value == 60
    volume = adapter.set_volume(55, "speaker")
    assert volume.value == 55
    assert volume.muted is True
    from eeg_backend.domain.system_controls import SystemControlError

    with pytest.raises(SystemControlError, match="变化"):
        adapter.set_volume(20, "stale-speaker")
    with pytest.raises(SystemControlError, match="变化"):
        adapter.set_brightness(20, "unplugged-display")


def test_windows_adapter_reports_independent_capabilities_and_ambiguous_monitors():
    from contextlib import nullcontext

    from eeg_backend.platform.windows.system_controls import WindowsControls

    class Audio:
        @staticmethod
        def GetSpeakers():
            raise OSError("No audio endpoint")

    class Method:
        @staticmethod
        def get_brightness(display):
            return [50]

    class Brightness:
        @staticmethod
        def list_monitors_info(allow_duplicates):
            return [
                dict(
                    name="相同型号",
                    serial="duplicate",
                    edid="same",
                    uid=None,
                    method=Method,
                    index=i,
                )
                for i in range(2)
            ]

    state = WindowsControls(Audio, Brightness, nullcontext).read()
    assert state.volume.supported is False and state.volume.value is None
    assert len(state.displays) == 2
    assert all(not d.supported and d.value is None for d in state.displays)
    assert len({d.id for d in state.displays}) == 2


def test_windows_factory_does_not_enable_session_zero(monkeypatch):
    from eeg_backend.platform.windows import system_controls

    monkeypatch.setattr(system_controls, "current_session_id", lambda: 0)
    state = system_controls.create_windows_controls().read()
    assert not state.volume.supported
    assert state.volume.value is None
    assert "Session 0" in state.brightness_reason


def test_failed_hardware_write_releases_serialization_lock(client):
    from eeg_backend.application.system_controls import SystemControls
    from eeg_backend.domain.system_controls import ControlsState, VolumeState

    class Hardware:
        def set_volume(self, value, device_id):
            raise OSError("device disconnected")

        def read(self):
            return ControlsState(
                platform="win32",
                volume=VolumeState(supported=False, reason="设备断开"),
                displays=[],
            )

    client.app.state.system_controls = SystemControls(Hardware())
    assert (
        client.put(
            "/api/system/controls/volume", json={"value": 50, "device_id": "speaker"}
        ).status_code
        == 503
    )
    assert client.get("/api/system/controls").status_code == 200


def test_missing_windows_runtime_does_not_prevent_backend_startup(monkeypatch):
    import builtins

    from eeg_backend.platform.windows import system_controls

    original = builtins.__import__

    def missing(name, *args, **kwargs):
        if name in ("comtypes", "pythoncom"):
            raise OSError("COM runtime unavailable")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(system_controls, "current_session_id", lambda: 1)
    monkeypatch.setattr(builtins, "__import__", missing)
    state = system_controls.create_windows_controls().read()
    assert state.volume.supported is False
    assert "不可用" in state.volume.reason


def test_cached_monitor_indices_are_refreshed_before_a_write():
    from contextlib import nullcontext
    from types import SimpleNamespace

    from eeg_backend.domain.system_controls import SystemControlError
    from eeg_backend.platform.windows.system_controls import WindowsControls

    class Method:
        current = ["A", "B"]
        writes = []

        @classmethod
        def get_brightness(cls, display):
            return [50]

        @classmethod
        def set_brightness(cls, value, display):
            cls.writes.append(cls.current[display])

    class Cache:
        def expire(self, key=None, startswith=None):
            if key == "windows_monitors_info_raw":
                Brightness.cached = list(Method.current)

    class Brightness:
        windows = SimpleNamespace(__cache__=Cache())
        cached = ["A", "B"]

        @classmethod
        def list_monitors_info(cls, allow_duplicates):
            return [
                dict(name=name, uid=name, serial=name, edid=name, index=i, method=Method)
                for i, name in enumerate(cls.cached)
            ]

    adapter = WindowsControls(None, Brightness, nullcontext)
    selected = adapter.read().displays[0].id
    Method.current = ["B"]  # A disconnected, but the third-party monitor list is still cached.
    with pytest.raises(SystemControlError, match="变化"):
        adapter.set_brightness(70, selected)
    assert Method.writes == []


def test_bound_brightness_target_is_retained_if_display_disappears_during_read():
    from contextlib import contextmanager, nullcontext

    from eeg_backend.platform.windows.system_controls import WindowsControls

    writes = []

    class Method:
        @staticmethod
        def get_brightness(display):
            return [50]

    class Brightness:
        @staticmethod
        def list_monitors_info(allow_duplicates):
            return [dict(name="A", uid="A", serial="A", method=Method, index=0)]

    class Target:
        connected = True

        def read(self):
            if not self.connected:
                raise OSError("A disconnected")
            self.connected = False  # Disconnect while pre-reading, B moves to index 0.
            return 50

        def write(self, value):
            if not self.connected:
                raise OSError("A disconnected")
            writes.append(("A", value))

    @contextmanager
    def bind(info):
        yield Target()

    adapter = WindowsControls(None, Brightness, nullcontext, bind_target=bind)
    selected = adapter.read().displays[0].id
    with pytest.raises(OSError, match="disconnected"):
        adapter.set_brightness(70, selected)
    assert writes == []


@pytest.mark.parametrize("missing", ["pycaw.pycaw", "screen_brightness_control"])
def test_optional_windows_capabilities_are_loaded_independently(monkeypatch, missing):
    import builtins
    from types import SimpleNamespace

    from eeg_backend.platform.windows import system_controls

    original = builtins.__import__
    endpoint = SimpleNamespace(GetMasterVolumeLevelScalar=lambda: 0.4, GetMute=lambda: False)
    audio = SimpleNamespace(
        GetSpeakers=lambda: SimpleNamespace(
            id="speaker", FriendlyName="Speaker", EndpointVolume=endpoint
        )
    )
    brightness = SimpleNamespace(list_monitors_info=lambda **kw: [])
    comtypes = SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: None)

    def importing(name, *args, **kwargs):
        if name == missing:
            raise ImportError("optional runtime unavailable")
        if name == "comtypes":
            return comtypes
        if name == "pycaw.pycaw":
            return SimpleNamespace(AudioUtilities=audio)
        if name == "screen_brightness_control":
            return brightness
        return original(name, *args, **kwargs)

    monkeypatch.setattr(system_controls, "current_session_id", lambda: 1)
    monkeypatch.setattr(builtins, "__import__", importing)
    adapter = system_controls.create_windows_controls()
    state = adapter.read()
    if missing == "pycaw.pycaw":
        assert adapter.brightness is brightness
        assert not state.volume.supported
        assert "没有检测到" in state.brightness_reason
    else:
        assert state.volume.supported and state.volume.value == 40
        assert "不可用" in state.brightness_reason


def test_brightness_can_use_pythoncom_when_audio_com_runtime_is_missing(monkeypatch):
    import builtins
    from types import SimpleNamespace

    from eeg_backend.platform.windows import system_controls

    original = builtins.__import__
    calls = []
    runtime = SimpleNamespace(
        CoInitialize=lambda: calls.append("init"), CoUninitialize=lambda: calls.append("release")
    )
    brightness = SimpleNamespace(list_monitors_info=lambda **kwargs: [])

    def importing(name, *args, **kwargs):
        if name in ("comtypes", "pycaw.pycaw"):
            raise ImportError("Audio component absent")
        if name == "pythoncom":
            return runtime
        if name == "screen_brightness_control":
            return brightness
        return original(name, *args, **kwargs)

    monkeypatch.setattr(system_controls, "current_session_id", lambda: 1)
    monkeypatch.setattr(builtins, "__import__", importing)
    adapter = system_controls.create_windows_controls()
    assert adapter.brightness is brightness
    assert "没有检测到" in adapter.read().brightness_reason
    assert calls == ["init", "release"]
