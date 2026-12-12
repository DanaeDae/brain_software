"""Spawn-safe worker: one reader, durable records and disposable previews."""

import errno
import queue
import time
from collections import deque
from contextlib import suppress
from ctypes import c_ubyte
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path
from threading import Event, Thread

from brainflow.exit_codes import BrainFlowError

from eeg_backend.acquisition.preview_filters import (
    DISPLAY_SECONDS,
    PROCESSING_SECONDS,
    PreviewFilter,
)
from eeg_backend.acquisition.recording import RecordingWriter
from eeg_backend.acquisition.spectrum import (
    SpectrumTail,
    SpectrumWindow,
    amplitude_spectrum,
    fft_window_size,
)
from eeg_backend.domain.acquisition import LiveEventSnapshot
from eeg_backend.infrastructure.devices.ab32_capture import AB32CaptureAdapter, AB32CaptureError
from eeg_backend.runtime.diagnostics import capture_fault

FILTERED_PREVIEW_INTERVAL = 0.1
FFT_PREVIEW_INTERVAL = 0.2
SAMPLE_READ_TIMEOUT = 5.0


class _PreviewWork:
    """Run one disposable preview at a time, with no backlog or shutdown wait."""

    def __init__(self):
        self.jobs = queue.Queue(1)
        self.results = queue.SimpleQueue()
        self.closed = Event()
        self.busy = False
        Thread(target=self._run, daemon=True, name="eeg-preview").start()

    def _run(self):
        while (task := self.jobs.get()) is not None and not self.closed.is_set():
            job, generation = task
            try:
                message, failed = job()
            except Exception:
                message, failed = {}, True
            self.results.put((message, failed, generation))

    def submit(self, job, generation):
        self.busy = True
        self.jobs.put_nowait((job, generation))

    def take(self):
        try:
            result = self.results.get_nowait()
        except queue.Empty:
            return None
        self.busy = False
        return result

    def close(self):
        self.closed.set()
        with suppress(queue.Full):
            self.jobs.put_nowait(None)


@dataclass
class WorkerConfig:
    session_id: str
    recording_root: Path
    adapter_config: dict
    parent_pid: int
    fft_enabled: c_ubyte | None = None
    collect_diagnostics: bool = False


class AcquisitionReadError(RuntimeError):
    def __init__(self, reason, message):
        self.reason = reason
        super().__init__(message)


def check_read_delay(seconds: float) -> None:
    if seconds >= 9:
        raise AcquisitionReadError("buffer_overrun", "采集数据读取不及时，采集已中断。")


def worker_main(config: WorkerConfig, commands: Connection, events: Connection, preview) -> None:
    adapter = AB32CaptureAdapter(config.session_id)
    writer = None
    stage = "prepare_device"
    received_samples = 0
    device_missing_samples = 0 if config.collect_diagnostics else None
    recording = False
    finalizing = False
    skipped = 0
    previous_read = time.monotonic()
    last_data = previous_read
    deadline = None
    paused_since = None
    pending_events: dict[tuple[float, float], LiveEventSnapshot] = {}
    preview_filter = None
    preview_work = None
    preview_generation = 0
    fft_tail = None
    preview_gaps: deque[int] = deque()
    preview_pauses: deque[int] = deque()
    spectrum_start = 0
    next_preview = 0.0
    next_fft = 0.0
    report_filter_failure = True
    released = False
    cleanup_warning = None
    preview.cancel_join_thread()  # A closed/slow viewer must not hold process exit open.

    def emit(kind, **values):
        events.send({"type": kind, "session_id": config.session_id, **values})

    def release_device(error=None):
        nonlocal released, cleanup_warning
        if released:
            return cleanup_warning
        released = True
        try:
            adapter.release()
        except Exception:
            pass
        else:
            if not getattr(error, "cleanup_failed", False):
                return None
        cleanup_warning = {
            "code": "cleanup_failed",
            "message": "未能确认采集盒已退出测试状态，请检查设备连接。",
        }
        return cleanup_warning

    def publish(message):
        nonlocal skipped
        message["preview_skipped_batches"] = skipped
        try:
            preview.put_nowait(message)
        except queue.Full:
            skipped += 1
            with suppress(queue.Empty):
                preview.get_nowait()
            message["preview_skipped_batches"] = skipped
            with suppress(queue.Full):
                preview.put_nowait(message)

    def collect_preview():
        nonlocal report_filter_failure
        if preview_work is None or (result := preview_work.take()) is None:
            return
        message, failed, generation = result
        if generation != preview_generation:
            return
        if failed and report_filter_failure:
            emit("preview_filter_failed")
            report_filter_failure = False
        if "window" in message or "fft" in message:
            publish(message)

    def add_pause_samples(message, end_sample):
        # Joining clients need the exact resume indices on both preview encodings.
        earliest = end_sample - PROCESSING_SECONDS * descriptor.sample_rate_hz
        while preview_pauses and preview_pauses[0] < earliest:
            preview_pauses.popleft()
        if preview_pauses:
            message["pause_samples"] = list(preview_pauses)

    def add_fft(message, end_sample, fft_samples, *, window=None, snapshot=None, history=None):
        size = fft_window_size(descriptor.sample_rate_hz)
        payload = {"end_sample": end_sample, "window_size": size, "raw": None}
        if snapshot is not None:
            payload["filtered"] = None
        if fft_samples is None:
            payload["unavailable"] = True
        else:
            try:
                payload["raw"] = amplitude_spectrum(fft_samples, size)
                if payload["raw"] is not None and window is not None:
                    filtered = window if history is None else preview_filter.window(
                        history_samples=history, snapshot=snapshot,
                    )
                    payload["filtered"] = amplitude_spectrum(filtered, size)
            except Exception:
                payload["unavailable"] = True
        message["fft"] = payload

    def read(*, draining=False):
        nonlocal previous_read, last_data, skipped, next_preview
        nonlocal stage, received_samples, next_fft, fft_tail, spectrum_start
        nonlocal device_missing_samples
        stage = "read_samples"
        now = time.monotonic()
        if not draining:
            check_read_delay(now - previous_read)
        previous_read = now
        batch = adapter.read_batch()
        if batch is None:
            return False
        received_samples += batch.sample_count
        if device_missing_samples is not None:
            for gap in batch.gaps:
                if gap.get("reason") != "device_sample_gap":
                    continue
                count = gap.get("missing_sample_count")
                if type(count) is not int or not 0 <= count < 2**53:
                    device_missing_samples = None  # Unknown counts must not interrupt recording.
                    break
                device_missing_samples += count
        last_data = now
        for marker in batch.markers:
            marker.event = pending_events.pop((marker.value, marker.requested_at), None)
        stage = "write_samples"
        first_write = config.collect_diagnostics and writer.count == 0
        writer.append(batch)
        if first_write and writer.count:
            # One independent receipt, including when nobody has subscribed to the preview.
            with suppress(OSError, EOFError):
                emit("first_sample")
        for marker in batch.markers:
            if marker.event is not None:
                emit("marker", marker=marker.model_dump())
        message = {"batch_sequence": batch.batch_sequence}
        end_sample = batch.first_sample_index + batch.sample_count
        fft_requested = (
            not draining and config.fft_enabled is not None and config.fft_enabled.value != 0
        )
        if fft_requested:
            try:
                if fft_tail is None:
                    fft_tail = SpectrumTail(
                        fft_window_size(descriptor.sample_rate_hz), len(descriptor.channels),
                    )
                fft_tail.append(batch.eeg, batch.first_sample_index, batch.sample_count, batch.gaps)
            except Exception:
                # A display allocation or FFT failure must not abort an otherwise valid recording.
                fft_tail = None
        else:
            fft_tail = None
        if preview_filter is not None:
            preview_filter.append(batch.eeg)
            preview_gaps.extend(
                index for gap in batch.gaps if type(index := gap.get("sample_index")) is int
            )
            if preview_gaps:
                spectrum_start = max(spectrum_start, preview_gaps[-1])
            first_sample = end_sample - DISPLAY_SECONDS * descriptor.sample_rate_hz
            while preview_gaps and preview_gaps[0] < first_sample:
                preview_gaps.popleft()
            if draining or now < next_preview:
                return True
            next_preview = now + FILTERED_PREVIEW_INTERVAL
            if preview_work.busy:
                skipped += 1
                return True

        fft_due = fft_requested and now >= next_fft
        if fft_due:
            next_fft = now + FFT_PREVIEW_INTERVAL
        fft_samples = fft_tail.samples if fft_due and fft_tail is not None else None
        add_pause_samples(message, end_sample)
        if preview_filter is not None:
            snapshot = preview_filter.snapshot()
            gaps = list(preview_gaps)
            size = fft_window_size(descriptor.sample_rate_hz)
            history = SpectrumWindow(end_sample, size, spectrum_start).filter_history(
                PROCESSING_SECONDS * descriptor.sample_rate_hz,
            )

            def render():
                window = None
                failed = False
                try:
                    window = preview_filter.window(snapshot=snapshot)
                    message["window"] = preview_filter.frame(end_sample, window=window)
                    if gaps:
                        message["gap_samples"] = gaps
                except BrainFlowError:
                    failed = True  # Raw samples must never be reported as a filtered window.
                if fft_due:
                    add_fft(message, end_sample, fft_samples, window=window, snapshot=snapshot,
                            history=history)
                return message, failed

            preview_work.submit(render, preview_generation)
        else:
            message["batch"] = batch.model_dump()
            if fft_due:
                add_fft(message, end_sample, fft_samples)
            publish(message)
        return True

    def finish(end_reason, *, device_error=None):
        nonlocal finalizing, stage
        timed_out = end_reason == "read_timeout"
        emit(
            "stopping", end_reason=end_reason,
            timed_out_at=int(time.time()) if timed_out else None,
            fault=capture_fault(stage, device_error) if device_error is not None else None,
            endpoint=getattr(device_error, "endpoint", None),
        )
        stage = "stop_stream"
        try:
            if paused_since is not None:
                writer.record_pause(time.monotonic() - paused_since)
            elif device_error is None:
                adapter.stop()
                while read(draining=True):
                    pass  # AB-32 drains only within its fixed post-stop deadline.
        finally:
            cleanup_warning = release_device(device_error)
        finalizing = True
        if timed_out and not writer.count:
            raise AcquisitionReadError("read_timeout", "未收到采集样本")
        stage = "finalize_recording"
        summary = writer.finalize()
        emit(
            "completed",
            summary=summary.model_dump(mode="json"),
            received_samples=received_samples,
            preview_skipped_batches=skipped,
            device_missing_samples=device_missing_samples,
            cleanup_warning=cleanup_warning,
        )

    try:
        adapter_config = {**config.adapter_config, "cancel_requested": commands.poll}
        descriptor = adapter.prepare(adapter_config)
        emit("ready", descriptor=descriptor.model_dump())
        while True:
            if commands.poll(0.05):
                command = commands.recv()  # EOF is the parent-death signal, including idle ready.
                kind = command["type"]
                if kind == "start" and not recording:
                    stage = "start_stream"
                    preview_filter = PreviewFilter.from_snapshot(
                        command["snapshot"], descriptor.sample_rate_hz, len(descriptor.channels),
                    )
                    if preview_filter is not None:
                        preview_work = _PreviewWork()
                    stage = "write_samples"
                    writer = RecordingWriter(
                        config.recording_root, config.session_id, descriptor, command["snapshot"]
                    )
                    stage = "start_stream"
                    adapter.start()
                    recording = True
                    previous_read = last_data = time.monotonic()
                    seconds = command.get("duration_seconds")
                    deadline = previous_read + seconds if seconds is not None else None
                    emit("recording")
                elif kind == "pause" and recording and paused_since is None:
                    preview_generation += 1
                    if deadline is not None and time.monotonic() >= deadline:
                        finish("duration_elapsed")
                        return
                    stage = "stop_stream"
                    try:
                        adapter.stop()
                        stopped_since, paused_at = time.monotonic(), time.time()
                        while read(draining=True):
                            pass
                    except AB32CaptureError as error:
                        if not writer.count:
                            raise
                        finish("pause_failed", device_error=error)
                        return
                    stage = "write_samples"
                    writer.flush()
                    paused_since = stopped_since
                    if pending_events:
                        emit(
                            "markers_unlocated",
                            uids=[event.marker_uid for event in pending_events.values()],
                        )
                    pending_events.clear()
                    emit("paused", paused_at=paused_at)
                elif kind == "channel_inputs":
                    try:
                        if paused_since is None:
                            raise AB32CaptureError("configuration_failed", "采集尚未暂停。")
                        adapter.set_input_types(command["changes"])
                    except AB32CaptureError:
                        emit("channel_inputs", confirmed=False)
                    else:
                        emit("channel_inputs", confirmed=True)
                elif kind == "resume" and paused_since is not None:
                    stage = "start_stream"
                    try:
                        adapter.resume()
                    except AB32CaptureError as error:
                        if not writer.count:
                            raise
                        finish("resume_failed", device_error=error)
                        return
                    previous_read = last_data = time.monotonic()
                    duration = previous_read - paused_since
                    writer.record_pause(duration)
                    if writer.count and (not preview_pauses or preview_pauses[-1] != writer.count):
                        preview_pauses.append(writer.count)
                    if deadline is not None:
                        deadline += duration
                    paused_since = None
                    # The waveform keeps its filter history. FFT starts a new segment.
                    spectrum_start = writer.count
                    fft_tail = None
                    next_preview = next_fft = 0.0
                    emit("resumed", duration_seconds=duration)
                elif kind == "stop":
                    if not recording:
                        emit("cancelled", cleanup_warning=release_device())
                        return
                    finish("manual_stop")
                    return
                elif kind == "marker" and recording and paused_since is None:
                    requested_at = command.get("requested_at", time.time())
                    adapter.insert_marker(command["value"], requested_at)
                    event = command.get("event")
                    if event is not None:
                        key = (command["value"], requested_at)
                        pending_events[key] = LiveEventSnapshot.model_validate(event)
                    writer.record_marker_request(command["value"], requested_at, event)
            collect_preview()
            if recording and paused_since is None:
                if deadline is not None and time.monotonic() >= deadline:
                    finish("duration_elapsed")
                    return
                if not read() and time.monotonic() - last_data > SAMPLE_READ_TIMEOUT:
                    finish("read_timeout")
                    return
    except Exception as error:
        reason = getattr(error, "reason", None)
        cleanup_warning = release_device(error)
        if reason == "cancelled" and writer is None:
            try:
                emit("cancelled", cleanup_warning=cleanup_warning)
            except (OSError, EOFError):
                pass
            return
        if isinstance(error, OSError) and error.errno == errno.ENOSPC:
            reason = "disk_full"
        if finalizing and reason is None:
            reason = "save_failed"
        save_result = "failed" if reason in {"save_failed", "disk_full"} else "unknown"
        if writer is not None and not writer.finalized:
            try:
                writer.abort(str(error))
            except OSError:
                pass  # Preserve the original file/SDK failure if the disk is unavailable.
        saved_samples = writer.durable_count if writer is not None else 0
        if saved_samples:
            save_result = "partial"
        elif received_samples == 0:
            save_result = "failed"
        try:
            emit(
                "failed", error={"code": "acquisition_failed", "message": str(error)},
                diagnostic_reason=reason, save_result=save_result,
                empty_timeout=finalizing and reason == "read_timeout",
                cleanup_warning=cleanup_warning,
                endpoint=getattr(error, "endpoint", None),
                fault=capture_fault(stage, error),
                received_samples=received_samples,
                saved_samples=saved_samples,
                preview_skipped_batches=skipped,
                device_missing_samples=device_missing_samples,
            )
        except (OSError, EOFError):
            pass
    finally:
        if preview_work is not None:
            preview_work.close()
        release_device()
        commands.close()
        events.close()
