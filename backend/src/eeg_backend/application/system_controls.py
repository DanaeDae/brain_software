"""Serialize desktop hardware access without blocking the ASGI event loop."""

import asyncio
import logging
import sys
import threading
from typing import Protocol

from eeg_backend.domain.system_controls import (
    ControlsState,
    DisplayState,
    SystemControlError,
    VolumeState,
)

logger = logging.getLogger(__name__)


class ControlsBackend(Protocol):
    def read(self) -> ControlsState: ...
    def set_volume(self, value: int, device_id: str) -> VolumeState: ...
    def set_brightness(self, value: int, display_id: str) -> DisplayState: ...


class UnsupportedControls:
    def __init__(self, reason: str):
        self.reason = reason

    def read(self) -> ControlsState:
        return ControlsState(
            platform=sys.platform,
            volume=VolumeState(supported=False, reason=self.reason),
            displays=[],
            brightness_reason=self.reason,
        )

    def set_volume(self, value: int, device_id: str) -> VolumeState:
        raise SystemControlError(409, self.reason)

    def set_brightness(self, value: int, display_id: str) -> DisplayState:
        raise SystemControlError(409, self.reason)


class SystemControls:
    def __init__(self, backend: ControlsBackend, timeout: float = 6):
        self.backend = backend
        self.timeout = timeout
        self._lock = threading.Lock()

    async def call(self, operation: str, *args):
        if not self._lock.acquire(blocking=False):
            raise SystemControlError(503, "系统控制正在执行，请稍后刷新重试")
        loop = asyncio.get_running_loop()
        future = loop.create_future()

        def deliver(result, error):
            if future.done():
                return
            if error is not None:
                future.set_exception(error)
            else:
                future.set_result(result)

        def worker():
            result, error = None, None
            try:
                result = getattr(self.backend, operation)(*args)
            except SystemControlError as reason:
                error = reason
            except Exception:
                logger.exception("System control failed: %s", operation)
                error = SystemControlError(503, "系统控制未完成，请刷新实际状态后重试")
            finally:
                self._lock.release()
            try:
                loop.call_soon_threadsafe(deliver, result, error)
            except RuntimeError:
                pass  # Request loop closed; a late hardware result must not revive it.

        threading.Thread(target=worker, name="eeg-system-control", daemon=True).start()
        try:
            return await asyncio.wait_for(future, timeout=self.timeout)
        except TimeoutError:
            raise SystemControlError(503, "系统控制超时，结果尚未确认，请稍后刷新") from None


def create_system_controls() -> SystemControls:
    if sys.platform != "win32":
        return SystemControls(UnsupportedControls("此功能仅支持 Windows 用户会话"))
    from eeg_backend.platform.windows.system_controls import create_windows_controls

    return SystemControls(create_windows_controls())
