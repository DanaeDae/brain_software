"""Windows current-user desktop controls. Third-party imports stay Windows-only."""

import hashlib
from collections import Counter
from contextlib import contextmanager

from eeg_backend.domain.system_controls import (
    ControlsState,
    DisplayState,
    SystemControlError,
    VolumeState,
)


class WindowsControls:
    def __init__(self, audio, brightness, com_context, bind_target=None):
        self.audio = audio
        self.brightness = brightness
        self.com_context = com_context
        if bind_target is None and getattr(brightness, "windows", None) is not None:
            from .brightness_target import NativeBrightnessTargets

            bind_target = NativeBrightnessTargets(brightness.windows).bind
        self.bind_target = bind_target

    def _speaker(self, expected_id: str | None = None):
        if self.audio is None:
            raise SystemControlError(409, "Windows 音频组件未安装或不可用")
        device = self.audio.GetSpeakers()
        if device is None:
            raise SystemControlError(409, "没有可用的默认音频输出设备")
        if expected_id is not None and device.id != expected_id:
            raise SystemControlError(409, "默认音频设备已变化，请刷新后重试")
        return device

    @staticmethod
    def _volume(device) -> VolumeState:
        endpoint = device.EndpointVolume
        return VolumeState(
            supported=True,
            value=round(float(endpoint.GetMasterVolumeLevelScalar()) * 100),
            muted=bool(endpoint.GetMute()),
            device_id=device.id,
            device_name=device.FriendlyName or "默认音频输出",
        )

    def _monitors(self):
        if self.brightness is None:
            raise SystemControlError(409, "Windows 亮度组件未安装或不可用")
        windows = getattr(self.brightness, "windows", None)
        if windows is not None:
            # Pinned SBC 0.27.2 caches discovery for 1s. Always refresh identities;
            # actual operations bind a stable instance/physical handle below.
            cache = getattr(windows, "__cache__", None)
            if cache is None:
                raise RuntimeError("Incompatible brightness runtime: missing cache adapter")
            cache.expire(key="windows_monitors_info_raw")
            cache.expire(startswith="vcp_brightness_")
        records = []
        for info in self.brightness.list_monitors_info(allow_duplicates=True):
            method = info["method"]
            identity = (method.__name__, info.get("uid"), info.get("serial"), info.get("edid"))
            key = hashlib.sha256(repr(identity).encode()).hexdigest()[:32]
            identifiable = any(identity[1:])
            records.append((key, info, identifiable))
        counts = Counter(key for key, _, _ in records)
        return [
            (key if counts[key] == 1 else f"{key}-{i}", info, identifiable and counts[key] == 1)
            for i, (key, info, identifiable) in enumerate(records)
        ]

    def _display(self, key, info, identifiable) -> DisplayState:
        name = info.get("name") or "显示器"
        if not identifiable:
            return DisplayState(
                id=key, name=name, supported=False, reason="无法唯一识别显示器，请检查连接后刷新"
            )
        try:
            if self.bind_target is not None:
                with self.bind_target(info) as target:
                    value = target.read()
            else:
                # Discovery-only library substitute; no index-based write fallback exists.
                values = info["method"].get_brightness(display=info["index"])
                if len(values) != 1:
                    raise ValueError("Display readback is not unique")
                value = int(values[0])
            if not 0 <= value <= 100:
                raise ValueError("Invalid display brightness")
            return DisplayState(id=key, name=name, supported=True, value=value)
        except Exception:
            return DisplayState(
                id=key,
                name=name,
                supported=False,
                reason="此显示器暂不支持亮度控制，或当前不可访问",
            )

    def read(self) -> ControlsState:
        with self.com_context():
            try:
                volume = self._volume(self._speaker())
            except Exception:
                volume = VolumeState(
                    supported=False, reason="无法读取默认音频设备，请检查连接后刷新"
                )
            try:
                displays = [self._display(*record) for record in self._monitors()]
                brightness_reason = "" if displays else "没有检测到可调节亮度的显示器"
            except Exception:
                displays = []
                brightness_reason = "亮度组件不可用或无法读取显示器信息，请检查连接后刷新"
            return ControlsState(
                platform="win32",
                volume=volume,
                displays=displays,
                brightness_reason=brightness_reason,
            )

    def set_volume(self, value: int, device_id: str) -> VolumeState:
        with self.com_context():
            device = self._speaker(device_id)
            try:
                device.EndpointVolume.SetMasterVolumeLevelScalar(value / 100, None)
                # Keep the existing mute state; changing volume must not silently unmute.
                return self._volume(device)
            finally:
                del device  # Release the endpoint before uninitializing this thread's COM.

    def set_brightness(self, value: int, display_id: str) -> DisplayState:
        with self.com_context():
            matches = [record for record in self._monitors() if record[0] == display_id]
            if len(matches) != 1:
                raise SystemControlError(409, "显示器连接已变化，请刷新并重新选择")
            key, info, identifiable = matches[0]
            if not identifiable or self.bind_target is None:
                raise SystemControlError(409, "无法唯一绑定显示器，请检查连接后刷新")
            with self.bind_target(info) as target:
                try:
                    target.read()  # Probe capability and obtain the physical brightness range.
                    target.write(value)
                    actual = target.read()
                    if not 0 <= actual <= 100:
                        raise SystemControlError(503, "亮度已提交但无法确认结果，请刷新实际状态")
                    return DisplayState(
                        id=key, name=info.get("name") or "显示器", supported=True, value=actual
                    )
                finally:
                    del target  # Release WMI objects before COM teardown.


def current_session_id() -> int:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcessId.restype = wintypes.DWORD
    kernel.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel.ProcessIdToSessionId.restype = wintypes.BOOL
    session = wintypes.DWORD()
    if not kernel.ProcessIdToSessionId(kernel.GetCurrentProcessId(), ctypes.byref(session)):
        raise ctypes.WinError(ctypes.get_last_error())
    return session.value


def create_windows_controls():
    from eeg_backend.application.system_controls import UnsupportedControls

    try:
        if current_session_id() == 0:
            return UnsupportedControls(
                "请从当前用户的工作站客户端启动后端，本功能不在 Session 0 中启用"
            )
    except Exception:
        return UnsupportedControls("无法确认 Windows 用户会话，系统控制未启用")
    try:
        import comtypes as com_runtime
    except Exception:
        try:
            import pythoncom as com_runtime
        except Exception:
            return UnsupportedControls("Windows COM 控制组件未安装或不可用，请检查安装")
    try:
        from pycaw.pycaw import AudioUtilities
    except Exception:
        AudioUtilities = None
    try:
        import screen_brightness_control as brightness
    except Exception:
        brightness = None

    @contextmanager
    def com_context():
        com_runtime.CoInitialize()
        try:
            yield
        finally:
            com_runtime.CoUninitialize()

    return WindowsControls(AudioUtilities, brightness, com_context)
