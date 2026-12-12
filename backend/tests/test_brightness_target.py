"""Windows native boundary substitutes; never access the host's actual displays."""

import ctypes
from ctypes import wintypes
from types import SimpleNamespace as NS

import pytest

from eeg_backend.domain.system_controls import SystemControlError
from eeg_backend.platform.windows.brightness_target import NativeBrightnessTargets


@pytest.fixture
def hardware():
    instance = "DISPLAY\\MODEL\\5&token&UID42_0"
    descriptor = NS(InstanceName=instance, WmiGetMonitorRawEEdidV1Block=lambda block: ([1, 2],))
    wmilevel = [40]
    wmireads = []

    def wmiread(**filters):
        wmireads.append(instance)
        # The real Windows provider returns no rows for this InstanceName filter.
        if filters:
            return []
        return [NS(InstanceName=instance, CurrentBrightness=wmilevel[0])]

    def wmiwrite(**kwargs):
        wmilevel[0] = kwargs["Brightness"]
        return (0,)

    connection = NS(
        WmiMonitorDescriptorMethods=lambda: [descriptor],
        WmiMonitorBrightness=wmiread,
        WmiMonitorBrightnessMethods=lambda **kw: [] if kw else [
            NS(InstanceName=instance, WmiSetBrightness=wmiwrite)
        ],
    )

    class Physical(ctypes.Structure):
        _fields_ = [("handle", wintypes.HANDLE), ("description", wintypes.WCHAR * 128)]

    logicals = [NS(handle=10)]
    connected = [True]
    released, writes = [], []
    native_level = [80]

    def count(handle, output):
        output._obj.value = 1
        return True

    def acquire(handle, count, output):
        output[0].handle = 12345
        return True

    def read(handle, code, kind, current, maximum):
        assert handle == 12345
        current._obj.value = native_level[0]
        maximum._obj.value = 200
        return connected[0]

    def write(handle, code, value):
        assert handle == 12345
        if connected[0]:
            writes.append((handle, value))
            native_level[0] = value
            return True
        return False

    api = NS(
        EnumDisplayMonitors=lambda: [(h, None, None) for h in logicals],
        GetMonitorInfo=lambda handle: {"Device": f"DISPLAY{handle}"},
    )

    def device(name, index, flags):
        if index != 0:
            raise OSError("no such adapter")
        return NS(DeviceID="\\\\?\\DISPLAY#MODEL#5&token&UID42#{guid}")

    api.EnumDisplayDevices = device
    windows = NS(
        wmi=NS(WMI=lambda **kw: connection),
        win32api=api,
        WMI=type("WMI", (), {}),
        VCP=type("VCP", (), {"_PHYSICAL_MONITOR": Physical}),
    )
    native = NS(
        GetNumberOfPhysicalMonitorsFromHMONITOR=count,
        GetPhysicalMonitorsFromHMONITOR=acquire,
        GetVCPFeatureAndVCPFeatureReply=read,
        SetVCPFeature=write,
        DestroyPhysicalMonitor=lambda handle: released.append(handle),
    )
    info = dict(uid="42", serial="serial", edid="0102", method=windows.VCP, index=0)
    return NS(
        provider=NativeBrightnessTargets(windows, native),
        windows=windows,
        info=info,
        connected=connected,
        logicals=logicals,
        released=released,
        writes=writes,
        native=native,
        wmireads=wmireads,
        instance=instance,
        connection=connection,
    )


def test_physical_target_preserves_handle_across_topology_change_and_scales_percent(hardware):
    h = hardware
    with h.provider.bind(h.info) as target:
        assert target.read() == 40
        h.logicals[:] = [NS(handle=99)]  # A different logical display now occupies index 0.
        target.write(65)
        assert target.read() == 65
    assert h.writes == [(12345, 130)]
    assert h.released == [12345]


def test_disconnected_physical_target_cannot_redirect_and_is_released(hardware):
    h = hardware
    with pytest.raises(OSError, match="set physical"):
        with h.provider.bind(h.info) as target:
            target.read()
            h.connected[0] = False
            h.logicals[:] = [NS(handle=99)]
            target.write(70)
    assert h.writes == []
    assert h.released == [12345]


def test_wmi_uses_instance_name_and_queries_fresh_readback(hardware):
    h = hardware
    h.info["method"] = h.windows.WMI
    with h.provider.bind(h.info) as target:
        assert target.read() == 40
        target.write(63)
        assert target.read() == 63
    assert h.wmireads == [h.instance, h.instance]
    assert not h.writes


@pytest.mark.parametrize("count", [0, 2])
def test_wmi_rejects_missing_or_duplicate_instances(hardware, count):
    h = hardware
    h.info["method"] = h.windows.WMI
    method = h.connection.WmiMonitorBrightnessMethods()[0]
    h.connection.WmiMonitorBrightnessMethods = lambda: [method] * count
    with pytest.raises(SystemControlError):
        with h.provider.bind(h.info):
            pytest.fail("missing or ambiguous target must not bind")


def test_wmi_ignores_other_panels_and_rejects_disconnected_readback(hardware):
    h = hardware
    h.info["method"] = h.windows.WMI
    method = h.connection.WmiMonitorBrightnessMethods()[0]

    def wrong_panel(**kwargs):
        pytest.fail("must not write another panel")

    h.connection.WmiMonitorBrightnessMethods = lambda: [
        NS(InstanceName="other", WmiSetBrightness=wrong_panel), method,
    ]
    with h.provider.bind(h.info) as target:
        target.write(63)
        assert target.read() == 63
        h.connection.WmiMonitorBrightness = lambda: [
            NS(InstanceName="other", CurrentBrightness=99),
        ]
        with pytest.raises(SystemControlError):
            target.read()


def test_binding_rejects_changed_identity_and_ambiguous_physical_panels(hardware):
    h = hardware
    h.info["uid"] = "99"
    with pytest.raises(SystemControlError, match="变化"):
        with h.provider.bind(h.info):
            pytest.fail("changed identity must not bind")
    h.info["uid"] = "42"

    def count(handle, output):
        output._obj.value = 2
        return True

    h.native.GetNumberOfPhysicalMonitorsFromHMONITOR = count
    with pytest.raises(SystemControlError, match="唯一"):
        with h.provider.bind(h.info):
            pytest.fail("ambiguous panels must not bind")
    assert not h.writes and not h.released
