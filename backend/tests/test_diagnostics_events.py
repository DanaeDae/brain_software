import errno
import io
import json
import time
from datetime import datetime, timedelta
from threading import Event
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from capture_fixture import CaptureFixtureAdapter
from test_acquisition_sessions import prepare_ready, setup, stop_and_wait  # noqa: F401


@pytest.fixture
def diagnostic_zip(setup):  # noqa: F811
    from eeg_backend.application.diagnostics import DiagnosticScan
    from eeg_backend.runtime.diagnostics import DiagnosticWriter

    manager, _, _, settings = setup
    directory = settings.database_path.parent / "logs"
    build = {"id": "b" * 64}
    writer = DiagnosticWriter(directory, "a" * 32, "1.0.0", build=build)
    finished = Event()
    start = datetime.now().astimezone() - timedelta(minutes=1)

    def record(code, **fields):
        writer.record(code, **fields)
        if code == "acquisition_ended":
            finished.set()

    def exported_events():
        assert finished.wait(12)
        writer.close()
        stop = datetime.now().astimezone() + timedelta(minutes=1)
        bundle = DiagnosticScan(directory, start, stop).bundle("1.0.0")
        with ZipFile(io.BytesIO(bundle)) as archive:
            assert json.loads(archive.read("manifest.json"))["builds"] == [build]
            content = archive.read("events.jsonl").decode()
        assert "sensitive" not in content
        rows = list(map(json.loads, content.splitlines()))
        assert len({row["acquisition_diagnostic_id"] for row in rows}) == 1
        assert all(row["build"] == build for row in rows)
        return [(row["event_code"], row["details"]) for row in rows]

    manager.diagnostics = SimpleNamespace(record=record)
    try:
        yield exported_events
    finally:
        writer.close()


def test_read_timeout_and_worker_exit_are_distinct(tmp_path):
    from eeg_backend.application.acquisition import AcquisitionManager

    events = []
    diagnostics = SimpleNamespace(record=lambda code, **fields: events.append((code, fields)))
    manager = AcquisitionManager(None, SimpleNamespace(data_dir=tmp_path), diagnostics=diagnostics)
    identity = "0b7dd925-9e12-4e5b-ab46-fcecc340acda"
    manager._record_failure(identity, "read_timeout")
    manager._record_failure(identity, "worker_exited")
    assert [code for code, _ in events] == [
        "acquisition_read_timeout",
        "acquisition_worker_exited",
    ]
    assert events[0][1]["acquisition_diagnostic_id"] == events[1][1]["acquisition_diagnostic_id"]
    assert events[0][1]["acquisition_diagnostic_id"] != identity
    assert events[0][1]["save_result"] == "unknown"


def test_recovery_keeps_diagnostic_id(setup):  # noqa: F811
    from sqlalchemy.orm import Session

    from eeg_backend.application.acquisition import AcquisitionManager
    from eeg_backend.infrastructure.persistence.models import AcquisitionSession

    manager, request, engine, settings = setup
    events = []
    manager.diagnostics = SimpleNamespace(
        record=lambda code, **fields: events.append((code, fields)),
    )
    session = prepare_ready(manager, request)
    stop_and_wait(manager, session.id, "cancelled")
    with Session(engine) as db:
        db.get(AcquisitionSession, session.id).state = "recording"
        db.commit()
    recovered = AcquisitionManager(engine, settings, diagnostics=manager.diagnostics)
    recovered.recover()
    by_code = dict(events)
    assert recovered.get(1, session.id).state == "interrupted"
    assert (
        by_code["device_prepared"]["acquisition_diagnostic_id"]
        == by_code["acquisition_recovered"]["acquisition_diagnostic_id"]
    )
    assert by_code["acquisition_recovered"]["save_result"] == "unknown"


def test_completion_requires_committed_record(setup, diagnostic_zip):  # noqa: F811
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from eeg_backend.domain.acquisition import AcquisitionError
    from eeg_backend.infrastructure.persistence.models import AcquisitionSession

    manager, request, engine, _ = setup
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    time.sleep(0.2)

    def reject_completed(db):
        if db.bind is engine and any(
            isinstance(row, AcquisitionSession) and row.state == "completed" for row in db.dirty
        ):
            raise RuntimeError("simulated commit failure")

    event.listen(Session, "before_commit", reject_completed)
    try:
        with pytest.raises(AcquisitionError, match="simulated commit failure"):
            stop_and_wait(manager, session.id, "completed")
    finally:
        event.remove(Session, "before_commit", reject_completed)
    assert manager.get(1, session.id).state == "failed"
    by_code = dict(diagnostic_zip())
    assert "acquisition_saved" not in by_code
    failure = by_code["acquisition_save_failed"]
    assert failure["save_result"] == "failed"
    assert failure["fault"]["stage"] == "index_recording"
    assert failure["fault"]["exception_type"] == "RuntimeError"
    assert failure["fault"]["frames"][-1]["function"] == "_complete"
    result = by_code["acquisition_ended"]
    assert result["recording_finalized"] is True
    assert result["index_committed"] is False
    assert result["first_sample_ms"] >= 0
    assert result["save_ms"] >= 0
    assert result["device_missing_samples"] == 0
    assert result["preview_skipped_batches"] >= 0
    assert by_code["acquisition_first_sample"]["elapsed_ms"] == result["first_sample_ms"]
    assert result["saved_samples"] == result["received_samples"] > 0
    assert result["save_result"] == "failed"


def interrupted_worker(reason, *args):
    from eeg_backend.acquisition import worker
    from eeg_backend.infrastructure.devices.ab32_capture import AB32CaptureError

    class DisconnectedAdapter(CaptureFixtureAdapter):
        def read_batch(self):
            if self.sequence:
                raise AB32CaptureError("stream_disconnected", "sensitive device response")
            return super().read_batch()

    class FailingWriter(worker.RecordingWriter):
        def append(self, batch):
            if self.count:
                raise OSError(errno.ENOSPC, "sensitive disk path")
            super().append(batch)

    worker.AB32CaptureAdapter = (
        DisconnectedAdapter if reason == "stream_disconnected" else CaptureFixtureAdapter
    )
    if reason == "disk_full":
        worker.RecordingWriter = FailingWriter
    worker.worker_main(*args)


@pytest.mark.parametrize(
    ("reason", "stage", "exception_type"),
    [("stream_disconnected", "read_samples", "AB32CaptureError"),
     ("disk_full", "write_samples", "OSError")],
)
def test_interrupted_acquisition_records_origin_and_saved_prefix(
    setup, diagnostic_zip, reason, stage, exception_type,  # noqa: F811
):
    manager, request, _, _ = setup
    manager.worker_factory = lambda *, target, args: manager.ctx.Process(
        target=interrupted_worker, args=(reason, *args),
    )
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    events = dict(diagnostic_zip())
    assert manager.get(1, session.id).state == "failed"
    failure = events["acquisition_failed"]
    assert failure["reason"] == reason
    assert failure["fault"]["stage"] == stage
    assert failure["fault"]["exception_type"] == exception_type
    assert failure["fault"]["frames"][-1]["file"] == "eeg_backend/acquisition/worker.py"
    assert "sensitive" not in repr(failure)
    result = events["acquisition_ended"]
    assert result["end_reason"] == reason
    assert result["received_samples"] >= result["saved_samples"] > 0
    if reason == "disk_full":
        assert result["received_samples"] > result["saved_samples"]
        assert failure["fault"]["errno"] == errno.ENOSPC
    assert result["save_result"] == "partial"
    assert result["index_committed"] is False


def timeout_worker(capture_sample, resume_after, *args):
    from eeg_backend.acquisition import worker

    class SilentAdapter(CaptureFixtureAdapter):
        def read_batch(self):
            if capture_sample and self.sequence == 0:
                return super().read_batch()
            if resume_after is not None and time.monotonic() - self.started >= resume_after:
                return super().read_batch()
            return None

    worker.AB32CaptureAdapter = SilentAdapter
    worker.worker_main(*args)


@pytest.mark.parametrize(
    ("capture_sample", "state"), [(False, "failed"), (True, "completed")],
)
def test_read_timeout_preserves_captured_samples(
    setup, diagnostic_zip, capture_sample, state,  # noqa: F811
):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from eeg_backend.acquisition.recording import recover_recording
    from eeg_backend.infrastructure.persistence.models import Examination

    manager, request, engine, _ = setup
    manager.worker_factory = lambda *, target, args: manager.ctx.Process(
        target=timeout_worker,
        args=(capture_sample, None, *args),
    )
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    events = diagnostic_zip()
    ended = manager._wait(1, session.id, {state})
    assert ended.error["code"] == "read_timeout"
    assert ended.ended_at - ended.started_at >= 5
    with Session(engine) as db:
        examination = db.scalar(select(Examination).where(
            Examination.acquisition_session_id == session.id,
        ))
    if capture_sample:
        assert examination is not None
        saved = recover_recording(manager.root / session.id)
        assert saved.valid_sample_count == ended.sample_count > 0
    else:
        assert examination is None
        assert ended.sample_count == 0
    by_code = dict(events)
    assert [code for code, _ in events].count("acquisition_read_timeout") == 1
    assert ("acquisition_saved" in by_code) == capture_sample
    assert "acquisition_worker_exited" not in by_code
    assert by_code["acquisition_read_timeout"]["fault"] == {"stage": "read_samples"}
    result = by_code["acquisition_ended"]
    assert result["end_reason"] == "read_timeout"
    assert result["received_samples"] == result["saved_samples"] == ended.sample_count
    assert result["save_result"] == ("saved" if capture_sample else "failed")
    assert result["index_committed"] is capture_sample


def test_previews_resume_in_same_session_after_four_seconds_of_silence(setup):  # noqa: F811
    manager, request, _, _ = setup
    manager.worker_factory = lambda *, target, args: manager.ctx.Process(
        target=timeout_worker, args=(True, 4, *args),
    )
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    deadline = time.monotonic() + 8
    while not (previews := manager.previews_after(session.id, 0)):
        assert manager.get(1, session.id).state == "recording"
        assert time.monotonic() < deadline, "missing preview after sampling resumed"
        time.sleep(0.025)
    batch = previews[0]["batch"]
    assert batch["session_id"] == session.id
    assert batch["first_sample_index"] > 0
    ended = stop_and_wait(manager, session.id, "completed")
    assert ended.sample_count >= batch["first_sample_index"] + batch["sample_count"]
    assert ended.error is None


def delayed_stop_receipt_worker(config, commands, events, preview):
    from capture_fixture import fixture_worker

    class DelayedStop:
        def send(self, event):
            if event["type"] == "stopping":
                time.sleep(0.3)
            events.send(event)

        def close(self):
            events.close()

    fixture_worker(config, commands, DelayedStop(), preview)


def test_manual_save_timing_includes_worker_ack_but_excludes_paused_time(
    setup, diagnostic_zip,  # noqa: F811
):
    manager, request, _, _ = setup
    manager.worker_factory = lambda *, target, args: manager.ctx.Process(
        target=delayed_stop_receipt_worker, args=args,
    )
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    time.sleep(0.2)
    manager.set_paused(1, session.id, paused=True)
    time.sleep(0.6)
    manager.set_paused(1, session.id, paused=False)
    requested = time.monotonic()
    stop_and_wait(manager, session.id, "completed")
    end = dict(diagnostic_zip())["acquisition_ended"]
    assert 275 <= end["save_ms"] <= round((time.monotonic() - requested) * 1000)
