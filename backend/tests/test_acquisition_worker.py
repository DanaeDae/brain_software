import multiprocessing as mp
import struct
import time

import numpy as np
import pytest
from capture_fixture import CaptureFixtureAdapter, fixture_worker
from test_preview_filters import reference_preview

from eeg_backend.acquisition.recording import recover_recording
from eeg_backend.acquisition.spectrum import amplitude_spectrum
from eeg_backend.acquisition.worker import WorkerConfig
from eeg_backend.domain.acquisition import PreviewFilterSettings
from eeg_backend.platform.windows.processes import start_without_console


def launch(tmp_path, *, target=fixture_worker, fft_enabled=None, collect_diagnostics=False):
    ctx = mp.get_context("spawn")
    control, child_control = ctx.Pipe()
    events, child_events = ctx.Pipe()
    preview = ctx.Queue(1)
    process = ctx.Process(
        target=target,
        args=(
            WorkerConfig(
                session_id="worker-test", recording_root=tmp_path, adapter_config={}, parent_pid=1,
                fft_enabled=fft_enabled, collect_diagnostics=collect_diagnostics,
            ),
            child_control,
            child_events,
            preview,
        ),
    )
    start_without_console(process)
    child_control.close()
    child_events.close()
    return process, control, events, preview


def receive(events, kind, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        assert events.poll(timeout), "worker event timeout"
        event = events.recv()
        assert event["type"] != "failed", event
        if event["type"] == kind:
            return event
    raise AssertionError(kind)


def cleanup(process, control, events, preview):
    control.close()
    events.close()
    process.join(3)
    if process.is_alive():
        process.terminate()
        process.join(3)
    preview.close()


def test_preview_overflow_preserves_raw_samples(tmp_path):
    process, control, events, preview = launch(tmp_path)
    try:
        receive(events, "ready")
        control.send({"type": "start", "snapshot": {}})
        receive(events, "recording")
        time.sleep(0.6)
        control.send({"type": "stop"})
        complete = receive(events, "completed")
        result = recover_recording(tmp_path / "worker-test")
        assert result.valid_sample_count >= 50
        assert complete["preview_skipped_batches"] > 0
        process.join(5)
        assert not process.is_alive()
    finally:
        cleanup(process, control, events, preview)


def test_paused_time_does_not_consume_automatic_duration(tmp_path):
    process, control, events, preview = launch(tmp_path)
    try:
        receive(events, "ready")
        control.send({"type": "start", "snapshot": {}, "duration_seconds": 0.6})
        receive(events, "recording")
        preview.get(timeout=5)
        control.send({"type": "pause"})
        receive(events, "paused")
        assert not events.poll(0.8)
        control.send({"type": "resume"})
        receive(events, "resumed")
        assert receive(events, "stopping")["end_reason"] == "duration_elapsed"
        assert receive(events, "completed")["summary"]["sample_count"] >= 125
    finally:
        cleanup(process, control, events, preview)


def test_preview_filter_applies_to_stream_without_changing_written_samples(tmp_path):
    process, control, events, preview = launch(tmp_path)
    try:
        descriptor = receive(events, "ready")["descriptor"]
        settings = PreviewFilterSettings(notch="power50", low_hz=0.5, high_hz=70, bandpass_order=1)
        control.send({"type": "start", "snapshot": {"preview_filters": settings.model_dump()}})
        receive(events, "recording")
        first, revised = [preview.get(timeout=5)["window"] for _ in range(2)]
        control.send({"type": "stop"})
        receive(events, "completed")
        channels = len(descriptor["channels"])
        path = tmp_path / "worker-test" / "samples.bin"
        raw = np.fromfile(path, dtype="<f8").reshape(-1, channels).T
        for payload in (first, revised):
            start, count, channel_count = struct.unpack_from("<QII", payload)
            assert start == 0  # The second window also replaces the first samples.
            assert channel_count == channels
            filtered = np.frombuffer(payload, "<f4", offset=16).reshape(channels, count)
            expected = reference_preview(
                raw[:, :count], descriptor["sample_rate_hz"], "power50", True, 1,
            )
            assert not np.allclose(filtered, raw[:, :count])
            np.testing.assert_array_equal(filtered, expected)
    finally:
        cleanup(process, control, events, preview)


def slow_filter_worker(config, *args):
    from eeg_backend.acquisition import preview_filters

    original = preview_filters.apply_capture_filters

    def wait_for_release(*args):
        (config.recording_root / "filter-entered").touch()
        while not (config.recording_root / "filter-released").exists():
            time.sleep(0.01)
        original(*args)

    preview_filters.apply_capture_filters = wait_for_release
    fixture_worker(config, *args)


def test_stop_finishes_while_a_preview_filter_is_blocked(tmp_path):
    process, control, events, preview = launch(tmp_path, target=slow_filter_worker)
    try:
        receive(events, "ready")
        settings = PreviewFilterSettings(low_hz=0.5, notch="off")
        control.send({"type": "start", "snapshot": {"preview_filters": settings.model_dump()}})
        receive(events, "recording")
        deadline = time.monotonic() + 5
        while not (tmp_path / "filter-entered").exists():
            assert time.monotonic() < deadline
            time.sleep(0.01)
        control.send({"type": "stop"})
        assert receive(events, "completed", timeout=2)["summary"]["sample_count"] > 0
        process.join(2)
        assert not process.is_alive()
    finally:
        (tmp_path / "filter-released").touch()
        cleanup(process, control, events, preview)


def test_filtered_preview_continues_across_pauses_without_a_gap(tmp_path):
    subscribed = mp.get_context("spawn").RawValue("B", 1)
    process, control, events, preview = launch(tmp_path, fft_enabled=subscribed)
    try:
        descriptor = receive(events, "ready")["descriptor"]
        channels = len(descriptor["channels"])
        rate = descriptor["sample_rate_hz"]
        settings = PreviewFilterSettings(notch="power50", low_hz=0.5, high_hz=70, bandpass_order=1)
        control.send({"type": "start", "snapshot": {"preview_filters": settings.model_dump()}})
        receive(events, "recording")
        preview.get(timeout=5)
        pauses = []
        partial = tmp_path / "worker-test.partial" / "samples.bin"
        for _ in range(2):
            control.send({"type": "pause"})
            receive(events, "paused")
            pauses.append(partial.stat().st_size // (channels * 8))
            control.send({"type": "resume"})
            receive(events, "resumed")
            while True:
                frame = preview.get(timeout=5)
                payload = frame["window"]
                start, count, _ = struct.unpack_from("<QII", payload)
                if start + count > pauses[-1]:
                    break
            assert start == 0
            assert not frame.get("gap_samples")

        for _ in range(25):
            spectrum = preview.get(timeout=5).get("fft")
            if spectrum and spectrum["filtered"] is not None:
                break
        else:
            raise AssertionError("FFT did not recover after acquiring a full window after resume")
        assert spectrum["end_sample"] - pauses[-1] >= spectrum["window_size"]
        control.send({"type": "stop"})
        receive(events, "completed")
        raw = np.fromfile(tmp_path / "worker-test" / "samples.bin", "<f8").reshape(-1, channels).T
        expected = reference_preview(raw[:, :count], rate, "power50", True, 1)
        actual = np.frombuffer(payload, "<f4", offset=16).reshape(channels, count)
        np.testing.assert_array_equal(actual, expected)
        post_pause = raw[:, pauses[-1]:spectrum["end_sample"]]
        assert spectrum["filtered"] == amplitude_spectrum(
            reference_preview(post_pause, rate, "power50", True, 1), spectrum["window_size"],
        )
    finally:
        cleanup(process, control, events, preview)


def broken_fft_worker(*args):
    from eeg_backend.acquisition import worker

    def fail(*args):
        raise MemoryError("FFT workspace unavailable")

    worker.amplitude_spectrum = fail
    fixture_worker(*args)


def test_spectrum_failure_preserves_filtered_waveform_and_recording(tmp_path):
    subscribed = mp.get_context("spawn").RawValue("B", 1)
    process, control, events, preview = launch(
        tmp_path, target=broken_fft_worker, fft_enabled=subscribed,
    )
    try:
        receive(events, "ready")
        control.send({"type": "start", "snapshot": {"preview_filters": {"notch": "narrow50"}}})
        receive(events, "recording")
        for _ in range(7):
            if events.poll():
                raise AssertionError(events.recv())
            frame = preview.get(timeout=1)
            if frame.get("fft", {}).get("unavailable"):
                assert "window" in frame
                break
        else:
            raise AssertionError("failed FFT did not produce an unavailable spectrum")
        control.send({"type": "stop"})
        assert receive(events, "completed")["summary"]["sample_count"] > 0
    finally:
        cleanup(process, control, events, preview)


def test_parent_disconnect_terminates_worker(tmp_path):
    process, control, events, preview = launch(tmp_path)
    try:
        receive(events, "ready")
        control.close()
        process.join(5)
        assert not process.is_alive()
    finally:
        cleanup(process, control, events, preview)


def test_stop_drains_read_batches(tmp_path):
    process, control, events, preview = launch(tmp_path)
    try:
        receive(events, "ready")
        control.send({"type": "start", "snapshot": {}})
        receive(events, "recording")
        time.sleep(0.15)
        control.send({"type": "stop"})
        complete = receive(events, "completed")
        result = recover_recording(tmp_path / "worker-test")
        assert complete["summary"]["sample_count"] == result.valid_sample_count
    finally:
        cleanup(process, control, events, preview)


def test_read_overrun_fails_instead_of_reporting_healthy():
    import pytest

    from eeg_backend.acquisition.worker import AcquisitionReadError, check_read_delay

    with pytest.raises(AcquisitionReadError) as failure:
        check_read_delay(11)
    assert failure.value.reason == "buffer_overrun"
    assert str(failure.value) == "采集数据读取不及时，采集已中断。"


def test_adapter_exception_emits_failed_event(tmp_path, monkeypatch):
    from eeg_backend.acquisition import worker

    class BrokenAdapter:
        def prepare(self, config):
            raise OSError("device connection failed")

        def release(self):
            pass

    monkeypatch.setattr(worker, "AB32CaptureAdapter", lambda _: BrokenAdapter())
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe()
    events, output = ctx.Pipe()
    preview = ctx.Queue(1)
    try:
        worker.worker_main(WorkerConfig("bad", tmp_path, {}, 0), child, output, preview)
        event = events.recv()
        assert event["type"] == "failed"
        assert event["error"]["message"] == "device connection failed"
    finally:
        parent.close()
        child.close()
        events.close()
        output.close()
        preview.close()


def test_completed_file_survives_parent_disconnect_before_notification(tmp_path, monkeypatch):
    from test_acquisition_recording import descriptor, samples

    from eeg_backend.acquisition import worker

    class Adapter:
        index = 0

        def prepare(self, config):
            return descriptor("ab32_test")

        def start(self):
            pass

        def stop(self):
            pass

        def release(self):
            pass

        def read_batch(self):
            if self.index >= 4:
                return None
            result = samples(self.index)
            self.index += 2
            return result

    class Events:
        def send(self, event):
            if event["type"] in {"completed", "failed"}:
                raise BrokenPipeError("parent died")

        def close(self):
            pass

    monkeypatch.setattr(worker, "AB32CaptureAdapter", lambda _: Adapter())
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe()
    preview = ctx.Queue(2)
    parent.send({"type": "start", "snapshot": {}})
    parent.send({"type": "stop"})
    try:
        worker.worker_main(WorkerConfig("record-1", tmp_path, {}, 0), child, Events(), preview)
        assert recover_recording(tmp_path / "record-1").state == "completed"
    finally:
        parent.close()
        child.close()
        preview.close()


def test_automatic_deadline_finalizes_without_stop_command(tmp_path):
    process, control, events, preview = launch(tmp_path)
    try:
        receive(events, "ready")
        control.send({"type": "start", "snapshot": {}, "duration_seconds": 1})
        receive(events, "recording")
        complete = receive(events, "completed", timeout=5)
        assert complete["summary"]["sample_count"] >= 200
        assert recover_recording(tmp_path / "worker-test").summary is not None
    finally:
        cleanup(process, control, events, preview)


class FixedDiagnosticCaptureAdapter(CaptureFixtureAdapter):
    def start(self):
        super().start()
        self.time_base = 1_700_000_000

    def _elapsed_samples(self):
        return 40

    def read_batch(self):
        batch = super().read_batch()
        if batch:
            batch.gaps.append({
                "sample_index": 4, "missing_sample_count": 3, "reason": "device_sample_gap",
            })
        return batch


def fixed_diagnostic_worker(*args):
    fixture_worker(*args, adapter=FixedDiagnosticCaptureAdapter)


class UncountedGapAdapter(FixedDiagnosticCaptureAdapter):
    def read_batch(self):
        batch = super().read_batch()
        if batch:
            batch.gaps[0]["missing_sample_count"] = None
        return batch


def uncounted_gap_worker(*args):
    fixture_worker(*args, adapter=UncountedGapAdapter)


@pytest.mark.parametrize(("worker", "missing_count"), [
    (fixed_diagnostic_worker, 3), (uncounted_gap_worker, None),
])
def test_acquisition_diagnostics_preserve_recorded_samples_and_block_checksums(
    tmp_path, worker, missing_count,
):
    observed = []
    for enabled in (False, True):
        directory = tmp_path / str(enabled)
        process, control, events, preview = launch(
            directory, target=worker, collect_diagnostics=enabled,
        )
        try:
            receive(events, "ready")
            control.send({"type": "start", "snapshot": {}})
            receive(events, "recording")
            if enabled:
                receive(events, "first_sample")
            assert preview.get(timeout=5)["batch_sequence"] == 0
            control.send({"type": "stop"})
            result = receive(events, "completed")
            assert result["device_missing_samples"] == (missing_count if enabled else None)
            root = directory / "worker-test"
            assert recover_recording(root).valid_sample_count == 40
            observed.append(tuple((root / name).read_bytes() for name in (
                "samples.bin", "timestamps.bin", "blocks.jsonl",
            )))
        finally:
            cleanup(process, control, events, preview)
    assert observed[0] == observed[1]
