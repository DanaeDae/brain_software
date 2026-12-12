"""Test-only AB-32 transport stand-in for acquisition lifecycle and browser tests."""

import time

import numpy as np
from sqlalchemy import select

from eeg_backend.acquisition import worker
from eeg_backend.domain.acquisition import ChannelDescription, DeviceDescriptor, Marker, SampleBatch
from eeg_backend.infrastructure.persistence.models import AcquisitionBoxSettings, Device

FIXTURE_SERIAL = "AB_EEG_F17E0001"
FIXTURE_UDN = "uuid:54127a55-1171-41f0-92aa-17e000000001"
FIXTURE_IP = "192.0.2.22"


def pair_capture_fixture(db):
    device = db.scalar(select(Device).where(Device.serial_number == FIXTURE_SERIAL))
    now = int(time.time())
    if device is None:
        device = Device(
            name="采集测试设备", device_type="AB-32", serial_number=FIXTURE_SERIAL,
            ab32_udn=FIXTURE_UDN, ip_address=FIXTURE_IP, connection_port=80,
            channel_count=32, default_sample_rate=250, created_at=now, updated_at=now,
        )
        db.add(device)
        db.flush()
    pairing = db.get(AcquisitionBoxSettings, 1)
    pairing.paired_device_id = device.id
    pairing.paired_at = now
    return device


class CaptureFixtureAdapter:
    def __init__(self, session_id):
        self.session_id = session_id
        self.index = self.sequence = 0
        self.segment_index = 0
        self.time_base = self.started = self.stop_index = None
        self.markers = []
        self.test_channels = set()

    def prepare(self, config):
        self.rate = config.get("sample_rate_hz", 250)
        self.channel_count = config.get("channel_count", 16)
        return DeviceDescriptor(
            source_type="ab32_test",
            device_identity={
                "model": "AB-32", "ip_address": config.get("device_ip", FIXTURE_IP),
                "serial_number": config.get("serial_number", FIXTURE_SERIAL),
                "udn": config.get("udn", FIXTURE_UDN),
            },
            channels=[ChannelDescription(id=str(i), name=f"EEG {i + 1}")
                      for i in range(self.channel_count)],
            sample_rate_hz=self.rate, timestamp_source="host_receive",
            capabilities={"markers": True, "impedance": False, "hardware_counter": True},
        )

    def start(self):
        self.started, self.time_base = time.monotonic(), time.time()

    def resume(self):
        self.segment_index = self.index
        self.stop_index = None
        self.start()

    def set_input_types(self, changes):
        for index, input_type in changes.items():
            if input_type == "test":
                self.test_channels.add(index)
            else:
                self.test_channels.discard(index)

    def read_batch(self):
        if self.started is None:
            return None
        available = self.stop_index if self.stop_index is not None else self._elapsed_samples()
        count = min(available - self.index, self.rate)
        if count <= 0:
            return None
        seconds = np.arange(self.index, self.index + count) / self.rate
        phase = np.arange(self.channel_count)[:, None] * 0.37
        signal = (
            65 * np.sin(2 * np.pi * 9 * seconds + phase)
            + 25 * np.sin(2 * np.pi * 50 * seconds)
        )
        for channel in self.test_channels:
            signal[channel] = np.where(seconds % 1 < 0.5, 60, -60)
        batch = SampleBatch(
            session_id=self.session_id, batch_sequence=self.sequence, first_sample_index=self.index,
            sample_count=count, timestamps=(
                self.time_base + seconds - self.segment_index / self.rate
            ).tolist(), eeg=signal.tolist(),
            markers=[Marker(value=value, requested_at=requested, sample_index=self.index)
                     for value, requested in self.markers],
        )
        self.index += count
        self.sequence += 1
        self.markers.clear()
        return batch

    def _elapsed_samples(self):
        return self.segment_index + int((time.monotonic() - self.started) * self.rate)

    def insert_marker(self, value, requested_at):
        self.markers.append((value, requested_at))

    def stop(self):
        if self.started is not None and self.stop_index is None:
            self.stop_index = self._elapsed_samples()

    def release(self):
        self.stop()


def fixture_worker(*args, adapter=CaptureFixtureAdapter):
    worker.AB32CaptureAdapter = adapter
    worker.worker_main(*args)


def install_capture_fixture(manager, *, adapter=CaptureFixtureAdapter):
    manager.worker_factory = lambda *, target, args: manager.ctx.Process(
        target=fixture_worker, args=args, kwargs={"adapter": adapter},
    )
