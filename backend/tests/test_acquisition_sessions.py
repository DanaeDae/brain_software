import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from capture_fixture import install_capture_fixture, pair_capture_fixture
from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.application.acquisition import AcquisitionManager
from eeg_backend.application.auth import create_user
from eeg_backend.application.patients import create_patient, delete_patients
from eeg_backend.application.settings import save_acquisition_box
from eeg_backend.domain.acquisition import AcquisitionError, PrepareSessionInput
from eeg_backend.domain.patients import PatientError, PatientInput
from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Device,
    Examination,
)
from eeg_backend.runtime.settings import Settings


@pytest.fixture
def setup(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings)
    create_user(settings, "demo", "Demo123456")
    engine = build_engine(settings)
    with Session(engine) as db:
        patient = create_patient(
            db, PatientInput(name="采集测试患者", birth_date="2000-01-01", sex="unknown")
        )
        device = pair_capture_fixture(db)
        device_id = device.id
        db.commit()
    manager = AcquisitionManager(engine, settings)
    install_capture_fixture(manager)
    request = PrepareSessionInput(
        patient_id=patient.id,
        device_id=device_id,
        request_key=str(uuid4()),
        channel_count=16,
        sample_rate_hz=250,
        gain=12,
        reference="ears",
    )
    yield manager, request, engine, settings
    manager.shutdown()
    engine.dispose()


def prepare_ready(manager, request):
    session = manager.prepare(1, request)
    return manager._wait(1, session.id, {"ready"})


def stop_and_wait(manager, session_id, state):
    manager.stop(1, session_id)
    return manager._wait(1, session_id, {state})


def recorded(manager, request):
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    time.sleep(0.15)
    return stop_and_wait(manager, session.id, "completed")


def test_prepare_retry_returns_same_session(setup):
    manager, request, _, _ = setup
    first = manager.prepare(1, request)
    assert manager.prepare(1, request).id == first.id


def test_ab32_capture_requires_the_current_paired_device(setup):
    manager, request, engine, _ = setup
    with pytest.raises(AcquisitionError, match="配对已变更"):
        manager.prepare(1, request.model_copy(update={"device_id": request.device_id + 1}))
    with Session(engine) as db:
        save_acquisition_box(db, None, 1, expected_device_id=request.device_id)
    with pytest.raises(AcquisitionError, match="请先配对"):
        manager.prepare(1, request)
    assert manager.active(1) is None


def test_retired_prepared_session_cannot_start(setup):
    manager, request, engine, _ = setup
    session_id = str(uuid4())
    with Session(engine) as db:
        db.add(AcquisitionSession(
            id=session_id, owner_id=1, patient_id=request.patient_id, device_id=request.device_id,
            request_key=request.request_key, state="ready", created_at=1,
            snapshot={"source_type": "synthetic"},
        ))
        db.commit()
    with pytest.raises(AcquisitionError) as error:
        manager.start(1, session_id)
    assert error.value.code == "unsupported_source"
    preserved = manager.get(1, session_id)
    assert preserved.state == "ready"
    assert preserved.started_at is None
    assert preserved.examination_code is None


def test_concurrent_prepare_reserves_single_slot(setup):
    manager, request, _, _ = setup

    def prepare(i):
        try:
            return manager.prepare(1, request.model_copy(update={"request_key": str(uuid4())})).id
        except AcquisitionError:
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(prepare, range(2)))
    assert len([r for r in results if r]) == 1


def test_duplicate_start_spawns_once(setup):
    manager, request, engine, _ = setup
    session = prepare_ready(manager, request)
    first = manager.start(1, session.id)
    assert manager.start(1, session.id).id == first.id
    time.sleep(0.15)
    assert stop_and_wait(manager, session.id, "completed").state == "completed"
    assert manager.stop(1, session.id).state == "completed"
    with Session(engine) as db:
        assert len(db.scalars(select(Examination)).all()) == 1


def test_start_freezes_number_and_midnight_save_keeps_it(setup, monkeypatch):
    from eeg_backend.application import acquisition

    manager, request, engine, _ = setup
    clock = [int(datetime.fromisoformat("2026-11-18T23:59:59+08:00").timestamp())]
    monkeypatch.setattr(acquisition, "time", SimpleNamespace(
        time=lambda: clock[0], monotonic=time.monotonic, sleep=time.sleep,
    ))
    prepared = prepare_ready(manager, request)
    assert prepared.examination_code is None
    first = manager.start(1, prepared.id)
    assert first.examination_code == "EX-20261118-0001"
    assert first.examination_uid is not None
    assert manager.start(1, prepared.id).examination_code == first.examination_code
    clock[0] += 2
    time.sleep(0.15)
    stop_and_wait(manager, prepared.id, "completed")
    with Session(engine) as db:
        record = db.scalar(select(Examination))
        assert record.eeg_number == "EX-20261118-0001"
        assert record.examination_uid == first.examination_uid
        assert record.storage_key == prepared.id
        assert record.recorded_at == first.started_at
        assert record.filename == "EX-20261118-0001.eegrecord.zip"
    import json

    manifest = json.loads((manager.root / prepared.id / "manifest.json").read_text())
    assert manifest["snapshot"]["examination_code"] == "EX-20261118-0001"


def test_failed_start_does_not_recycle_number(setup):
    manager, request, _, _ = setup
    prepared = prepare_ready(manager, request)
    process, command, events, previews = manager.handles[prepared.id]

    class FailedStart:
        def send(self, message):
            if message["type"] == "start":
                raise BrokenPipeError("simulated start transport failure")
            return command.send(message)

        def __getattr__(self, name):
            return getattr(command, name)

    manager.handles[prepared.id] = process, FailedStart(), events, previews
    with pytest.raises(BrokenPipeError):
        manager.start(1, prepared.id)
    reserved = manager.get(1, prepared.id).examination_code
    assert reserved is not None
    assert manager.prepare(1, request).examination_code == reserved
    stop_and_wait(manager, prepared.id, "cancelled")
    next_session = prepare_ready(
        manager, request.model_copy(update={"request_key": str(uuid4())}),
    )
    next_code = manager.start(1, next_session.id).examination_code
    assert next_code == reserved[:-4] + "0002"


def test_deleted_record_does_not_recycle_number_for_another_patient(setup):
    from eeg_backend.application.patients import delete_record

    manager, request, engine, _ = setup
    completed = recorded(manager, request)
    with Session(engine) as db:
        record = db.scalar(select(Examination))
        assert record.eeg_number == completed.examination_code
        delete_record(db, request.patient_id, record.id)
        patient = create_patient(
            db, PatientInput(name="第二位患者", birth_date="1990-01-01", sex="unknown")
        )
    second = prepare_ready(manager, request.model_copy(update={
        "request_key": str(uuid4()), "patient_id": patient.id,
    }))
    assert manager.start(1, second.id).examination_code == completed.examination_code[:-4] + "0002"


def test_disabled_configuration_during_prepare_rejected(setup, monkeypatch):
    manager, request, engine, _ = setup
    from eeg_backend.application import acquisition

    freeze = acquisition.freeze_configuration

    def disable(*args, **kwargs):
        with Session(engine) as db:
            db.get(Device, request.device_id).disabled_at = 1
            db.commit()
        return freeze(*args, **kwargs)

    monkeypatch.setattr(acquisition, "freeze_configuration", disable)
    with pytest.raises(AcquisitionError, match="停用"):
        prepare_ready(manager, request)
    assert manager.active(1) is None


def test_completed_file_without_index_recovers_once(setup):
    manager, request, engine, settings = setup
    result = recorded(manager, request)
    with Session(engine) as db:
        db.query(Examination).delete()
        db.get(AcquisitionSession, result.id).state = "stopping"
        db.commit()
    recovered = AcquisitionManager(engine, settings)
    recovered.recover()
    recovered.recover()
    with Session(engine) as db:
        assert len(db.scalars(select(Examination)).all()) == 1


def test_restart_marks_running_session_interrupted(setup):
    manager, request, engine, settings = setup
    session = prepare_ready(manager, request)
    stop_and_wait(manager, session.id, "cancelled")
    with Session(engine) as db:
        db.get(AcquisitionSession, session.id).state = "recording"
        db.commit()
    recovered = AcquisitionManager(engine, settings)
    recovered.recover()
    assert recovered.get(1, session.id).state == "interrupted"
    recovered.shutdown()


def test_cancel_ready_releases_slot(setup):
    manager, request, _, _ = setup
    session = prepare_ready(manager, request)
    stop_and_wait(manager, session.id, "cancelled")
    assert manager.active(1) is None


def test_patient_delete_during_acquisition_conflicts(setup):
    manager, request, engine, _ = setup
    manager.prepare(1, request)
    with Session(engine) as db, pytest.raises(PatientError):
        delete_patients(db, [request.patient_id])


def test_concurrent_start_is_idempotent(setup):
    manager, request, _, _ = setup
    session = prepare_ready(manager, request)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: manager.start(1, session.id), range(2)))
    assert all(result.id == session.id for result in results)


def test_partial_recording_recovery_keeps_valid_sample_count(setup):
    import json

    manager, request, engine, settings = setup
    result = recorded(manager, request)
    source = settings.data_dir / "records" / result.id
    manifest = json.loads((source / "manifest.json").read_text("utf-8"))
    manifest["state"] = "interrupted"
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    source.rename(source.with_suffix(".partial"))
    with Session(engine) as db:
        db.query(Examination).delete()
        row = db.get(AcquisitionSession, result.id)
        row.state = "recording"
        row.sample_count = 0
        db.commit()
    recovered = AcquisitionManager(engine, settings)
    recovered.recover()
    view = recovered.get(1, result.id)
    assert view.state == "interrupted"
    assert view.sample_count > 0


def test_failed_partial_is_rescanned_only_when_files_change(setup, monkeypatch):
    from eeg_backend.application import acquisition

    manager, request, engine, settings = setup
    result = recorded(manager, request)
    complete = settings.data_dir / "records" / result.id
    partial = complete.rename(complete.with_suffix(".partial"))
    with Session(engine) as db:
        db.query(Examination).delete()
        db.get(AcquisitionSession, result.id).state = "failed"
        db.commit()
    original = acquisition.recover_recording
    scans = []

    def track(path):
        scans.append(path)
        return original(path)

    monkeypatch.setattr(acquisition, "recover_recording", track)
    AcquisitionManager(engine, settings).recover()
    AcquisitionManager(engine, settings).recover()
    assert scans == [partial]
    with (partial / "events.jsonl").open("ab") as stream:
        stream.write(b"partial tail")
    AcquisitionManager(engine, settings).recover()
    assert scans == [partial, partial]


def test_completed_session_releases_preview_buffer(setup):
    manager, request, _, _ = setup
    result = recorded(manager, request)
    deadline = time.monotonic() + 5
    while result.id in manager.handles and time.monotonic() < deadline:
        time.sleep(0.02)
    assert result.id not in manager.preview_batches


def test_commit_failure_after_file_finalization_recovers_once(setup, monkeypatch):
    from sqlalchemy.exc import OperationalError

    from eeg_backend.domain.acquisition import LiveMarkerInput
    from eeg_backend.infrastructure.persistence.models import (
        EventDefinition,
        ExaminationEventMarker,
    )

    manager, request, engine, settings = setup
    session = prepare_ready(manager, request)
    manager.start(1, session.id)
    with Session(engine) as db:
        event_uid = db.scalar(select(EventDefinition.event_uid).where(
            EventDefinition.version == 1, EventDefinition.deleted_at.is_(None),
        ))
    uid = str(uuid4())
    placed = manager.mark_event(1, session.id, LiveMarkerInput(
        marker_uid=uid, event_uid=event_uid, event_version=1,
    ))
    commit = Session.commit
    failed = [False]

    def commit_once(db):
        if not failed[0] and any(
            isinstance(item, AcquisitionSession) and item.state == "completed"
            for item in db.dirty
        ):
            failed[0] = True
            raise OperationalError("COMMIT", {}, Exception("disk temporarily unavailable"))
        return commit(db)

    monkeypatch.setattr(Session, "commit", commit_once)
    with pytest.raises(AcquisitionError):
        stop_and_wait(manager, session.id, "completed")
    assert manager.get(1, session.id).state == "failed"
    assert (settings.data_dir / "records" / session.id).is_dir()
    recovered = AcquisitionManager(engine, settings)
    recovered.recover()
    recovered.recover()
    with Session(engine) as db:
        assert len(db.scalars(select(Examination)).all()) == 1
        assert db.get(AcquisitionSession, session.id).state == "completed"
        [marker] = db.scalars(select(ExaminationEventMarker)).all()
        assert marker.marker_uid == uid
        assert marker.sample_index == placed.sample_index


def test_configuration_lock_covers_ready_transition(setup, monkeypatch):
    from threading import Event

    from eeg_backend.application import acquisition
    from eeg_backend.infrastructure.persistence.models import Device

    manager, request, engine, _ = setup
    freeze = acquisition.freeze_configuration
    attempted, finished = Event(), Event()

    def disable():
        attempted.set()
        with Session(engine) as db:
            row = db.get(Device, request.device_id)
            row.disabled_at = 1
            db.commit()
        finished.set()

    with ThreadPoolExecutor(1) as pool:
        futures = []

        def freezing(*args, **kwargs):
            result = freeze(*args, **kwargs)
            futures.append(pool.submit(disable))
            assert attempted.wait(2)
            assert not finished.wait(0.2), "configuration changed before ready was committed"
            return result

        monkeypatch.setattr(acquisition, "freeze_configuration", freezing)
        prepare_ready(manager, request)
        futures[0].result(timeout=3)


def test_adapter_type_changed_during_prepare_is_rejected(setup, monkeypatch):
    from eeg_backend.application import acquisition

    manager, request, engine, _ = setup
    freeze = acquisition.freeze_configuration

    def changed(*args, **kwargs):
        with Session(engine) as db:
            db.get(Device, request.device_id).device_type = "Pony"
            db.commit()
        return freeze(*args, **kwargs)

    monkeypatch.setattr(acquisition, "freeze_configuration", changed)
    with pytest.raises(AcquisitionError, match="设备类型已变更"):
        prepare_ready(manager, request)
