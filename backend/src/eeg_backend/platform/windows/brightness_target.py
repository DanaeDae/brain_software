"""Bind brightness operations to an instance/handle, never a changing screen index."""

import ctypes
import re
from contextlib import contextmanager
from ctypes import wintypes


def _changed():
    from eeg_backend.domain.system_controls import SystemControlError

    return SystemControlError(409, "显示器连接已变化或无法唯一绑定，请刷新并重新选择")


class PhysicalTarget:
    def __init__(self, native, handle):
        self.native = native
        self.handle = handle
        self.maximum = None

    def read(self):
        current, maximum = wintypes.DWORD(), wintypes.DWORD()
        if not self.native.GetVCPFeatureAndVCPFeatureReply(
            self.handle, 0x10, None, ctypes.byref(current), ctypes.byref(maximum)
        ):
            raise OSError("Unable to read physical display brightness")
        if not maximum.value or current.value > maximum.value:
            raise OSError("Invalid physical display brightness range")
        self.maximum = maximum.value
        return round(current.value * 100 / maximum.value)

    def write(self, value):
        if self.maximum is None:
            raise OSError("Brightness range has not been read")
        if not self.native.SetVCPFeature(self.handle, 0x10, round(value * self.maximum / 100)):
            raise OSError("Unable to set physical display brightness")


class WmiTarget:
    def __init__(self, connection, instance, method):
        self.connection = connection
        self.instance = instance
        self.method = method

    def read(self):
        # Query afresh: a WMI result object is a snapshot, not live readback.
        # WQL filtering of backslash-containing InstanceName values can return no rows.
        values = [
            item for item in self.connection.WmiMonitorBrightness()
            if item.InstanceName == self.instance
        ]
        if len(values) != 1:
            raise _changed()
        return int(values[0].CurrentBrightness)

    def write(self, value):
        result = self.method.WmiSetBrightness(Brightness=value, Timeout=0)
        if result and any(code != 0 for code in result):
            raise OSError("WMI rejected brightness adjustment")


class NativeBrightnessTargets:
    def __init__(self, windows, native=None):
        self.windows = windows
        self.native = native

    def _native(self):
        if self.native is None:
            native = ctypes.WinDLL("dxva2", use_last_error=True)
            pointer = ctypes.POINTER(wintypes.DWORD)
            native.GetNumberOfPhysicalMonitorsFromHMONITOR.argtypes = [wintypes.HANDLE, pointer]
            native.GetPhysicalMonitorsFromHMONITOR.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                ctypes.POINTER(self.windows.VCP._PHYSICAL_MONITOR),
            ]
            native.DestroyPhysicalMonitor.argtypes = [wintypes.HANDLE]
            native.GetVCPFeatureAndVCPFeatureReply.argtypes = [
                wintypes.HANDLE,
                wintypes.BYTE,
                pointer,
                pointer,
                pointer,
            ]
            native.SetVCPFeature.argtypes = [wintypes.HANDLE, wintypes.BYTE, wintypes.DWORD]
            self.native = native
        return self.native

    @staticmethod
    def _instance_token(instance):
        return instance.removesuffix("_0").split("\\")[-1]

    def _matches(self, descriptor, info):
        token = self._instance_token(descriptor.InstanceName)
        if info.get("uid"):
            uid = re.search(r"UID(\d+)", token)
            if uid is None or uid.group(1) != str(info["uid"]):
                return False
        if info.get("edid"):
            raw = descriptor.WmiGetMonitorRawEEdidV1Block(0)[0]
            return bytes(raw).hex() == info["edid"].lower()
        # SBC uses this device instance token as serial when EDID is unavailable.
        return token == info.get("serial")

    @contextmanager
    def bind(self, info):
        connection = self.windows.wmi.WMI(namespace="wmi")
        descriptors = [
            d for d in connection.WmiMonitorDescriptorMethods() if self._matches(d, info)
        ]
        if len(descriptors) != 1:
            raise _changed()
        instance = descriptors[0].InstanceName
        if info["method"] is self.windows.WMI:
            methods = [
                item for item in connection.WmiMonitorBrightnessMethods()
                if item.InstanceName == instance
            ]
            if len(methods) != 1:
                raise _changed()
            yield WmiTarget(connection, instance, methods[0])
            return
        if info["method"] is not self.windows.VCP:
            raise _changed()
        token = self._instance_token(instance)
        api = self.windows.win32api
        matches = []
        for entry in api.EnumDisplayMonitors():
            logical = entry[0].handle
            device = api.GetMonitorInfo(logical)["Device"]
            # Match the full device instance, not the order returned by enumeration.
            for index in range(5):
                try:
                    identity = api.EnumDisplayDevices(device, index, 1).DeviceID
                except Exception:
                    continue
                parts = identity.split("#")
                if len(parts) > 2 and parts[2] == token:
                    matches.append((logical, device, index, identity))
        if len(matches) != 1:
            raise _changed()
        logical, device, index, identity = matches[0]
        native = self._native()
        count = wintypes.DWORD()
        if not native.GetNumberOfPhysicalMonitorsFromHMONITOR(logical, ctypes.byref(count)):
            raise _changed()
        # Multiple physical panels behind one logical monitor cannot be identified safely.
        if count.value != 1:
            raise _changed()
        physical = (self.windows.VCP._PHYSICAL_MONITOR * 1)()
        if not native.GetPhysicalMonitorsFromHMONITOR(logical, 1, physical):
            raise _changed()
        handle = physical[0].handle
        try:
            if (
                api.GetMonitorInfo(logical)["Device"] != device
                or api.EnumDisplayDevices(device, index, 1).DeviceID != identity
            ):
                raise _changed()
            yield PhysicalTarget(native, handle)
        finally:
            native.DestroyPhysicalMonitor(handle)
