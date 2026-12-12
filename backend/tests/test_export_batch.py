"""Batch jobs preserve standard file semantics and the one-shot export boundary."""

import io
import json
import time
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import edfio
import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session
from test_acquisition_sessions import setup  # noqa: F401
from test_export_manager import exports  # noqa: F401

from eeg_backend.domain import exports as domain
from eeg_backend.infrastructure.persistence.models import AcquisitionSession, Examination


def batch(pid, records, fmt="edf", key=None):
    return domain.BatchExportRequest(
        records=[{"patient_id": pid, "record_id": rid} for rid in records],
        format=fmt,
        request_key=key or uuid4(),
    )


def clone_record(engine, rid, *, eeg_number="AB32-TEST-2"):
    with Session(engine) as db:
        source = db.get(Examination, rid)
        data = {
            c.name: getattr(source, c.name) for c in Examination.__table__.columns if c.name != "id"
        }
        from export_support import make_record

        raw = make_record(
            Path(engine.url.database).parent / "records", 250, source_type=source.source_type,
        )
        manifest_path = raw.recording_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["snapshot"]["patient_id"] = source.patient_id
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        old_session = db.get(AcquisitionSession, source.acquisition_session_id)
        session_data = {
            c.name: getattr(old_session, c.name) for c in AcquisitionSession.__table__.columns
        }
        session_data.update(
            id=raw.session_id, request_key=str(uuid4()), examination_uid=None, examination_code=None
        )
        db.add(AcquisitionSession(**session_data))
        data.update(
            eeg_number=eeg_number,
            examination_uid=str(uuid4()),
            acquisition_session_id=raw.session_id,
            storage_key=raw.session_id,
        )
        target = Examination(**data)
        db.add(target)
        db.commit()
        return target.id


def finish(manager, job):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        view = manager.get(1, job.job_id)
        if view.state not in domain.RUNNING_EXPORT_STATES:
            return view
        time.sleep(0.02)
    pytest.fail("batch export did not terminate")


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
def test_batch_real_zip_has_two_valid_members_and_retires(exports, fmt):  # noqa: F811
    manager, pid, rid, engine, settings = exports
    other = clone_record(engine, rid)
    with Session(engine) as db:
        db.get(Examination, rid).eeg_number = "AB32-TEST-1"
        db.commit()
    raw = {p: p.read_bytes() for p in (settings.data_dir / "records").glob("*/*") if p.is_file()}
    job = manager.create_batch(1, batch(pid, [rid, other], fmt))
    ready = finish(manager, job)
    assert ready.state == "ready", ready
    assert ready.record_id == rid and ready.record_count == ready.completed_count == 2
    assert ready.current_record_id is None
    assert ready.filename.endswith(".zip")
    assert (
        "patient" not in ready.model_dump_json()
        and str(settings.data_dir) not in ready.model_dump_json()
    )
    worker = manager.jobs[job.job_id]
    worker.thread.join(5)
    lease = manager.acquire_download(1, job.job_id)
    assert list(worker.directory.iterdir()) == [lease.path]
    with ZipFile(lease.path) as archive:
        assert archive.namelist() == [f"AB32-TEST-1.{fmt}", f"AB32-TEST-2.{fmt}"]
        for name in archive.namelist():
            data = archive.read(name)
            assert data.startswith(b"0       " if fmt == "edf" else b"\xffBIOSEMI")
            reader = edfio.read_edf if fmt == "edf" else edfio.read_bdf
            decoded = reader(io.BytesIO(data))
            assert decoded.signals[0].sampling_frequency == 250
            assert decoded.signals[0].data.size > 0
    lease.release()
    assert not lease.path.exists()
    with pytest.raises(domain.ExportError):
        manager.get(1, job.job_id)
    assert all(p.read_bytes() == data for p, data in raw.items())


def test_batch_retries_and_single_or_order_conflict(exports):  # noqa: F811
    manager, pid, rid, engine, _ = exports
    other = clone_record(engine, rid)
    request = batch(pid, [rid, other])
    job = manager.create_batch(1, request)
    assert manager.create_batch(1, request).job_id == job.job_id
    for conflict in [
        batch(pid, [other, rid], key=request.request_key),
        batch(pid, [rid, other], "bdf", request.request_key),
    ]:
        with pytest.raises(domain.ExportError) as error:
            manager.create_batch(1, conflict)
        assert error.value.code == "request_key_conflict"
    with pytest.raises(domain.ExportError) as error:
        manager.create(
            1, pid, rid, domain.ExportRequest(format="edf", request_key=request.request_key)
        )
    assert error.value.code == "request_key_conflict"


def test_batch_rejects_invalid_selection_before_worker(exports):  # noqa: F811
    manager, pid, rid, engine, _ = exports
    other = clone_record(engine, rid)
    for records in [[rid], [rid, rid], [rid] * 101]:
        with pytest.raises(ValidationError):
            batch(pid, records)
    with pytest.raises(domain.ExportError) as error:
        manager.create_batch(1, batch(pid, [rid, other + 100]))
    assert error.value.status == 404 and manager.active is None and not manager.jobs


def test_batch_revalidates_every_source_for_status_and_download(exports):  # noqa: F811
    manager, pid, rid, engine, _ = exports
    other = clone_record(engine, rid)
    job = manager.create_batch(1, batch(pid, [rid, other]))
    assert finish(manager, job).state == "ready"
    for action in [manager.get, manager.acquire_download, manager.cancel]:
        with pytest.raises(domain.ExportError) as error:
            action(2, job.job_id)
        assert error.value.status == 403
    with Session(engine) as db:
        db.get(Examination, other).deleted_at = 1
        db.commit()
    for action in [manager.get, manager.acquire_download]:
        with pytest.raises(domain.ExportError) as error:
            action(1, job.job_id)
        assert error.value.status == 404
    manager.cancel(1, job.job_id)


def test_batch_cancel_cleans_all_outputs(exports):  # noqa: F811
    manager, pid, rid, engine, _ = exports
    other = clone_record(engine, rid)
    job = manager.create_batch(1, batch(pid, [rid, other]))
    worker = manager.jobs[job.job_id]
    assert manager.cancel(1, job.job_id).state == "cancelled"
    worker.thread.join(5)
    manager.cleanup()
    assert not worker.directory.exists() and manager.active is None


def test_batch_admission_accounts_for_archive_and_current_member(exports):  # noqa: F811
    manager, pid, rid, engine, _ = exports
    other = clone_record(engine, rid)
    manager.limits = domain.ExportLimits(max_bytes=4096)
    with pytest.raises(domain.ExportError) as error:
        manager.create_batch(1, batch(pid, [rid, other]))
    assert error.value.code == "insufficient_space"


def test_deleted_later_source_prevents_publication_and_cleans_job(exports):  # noqa: F811
    manager, pid, rid, engine, _ = exports
    other = clone_record(engine, rid)
    job = manager.create_batch(1, batch(pid, [rid, other]))
    worker = manager.jobs[job.job_id]
    with Session(engine) as db:
        db.get(Examination, other).deleted_at = 1
        db.commit()
    worker.thread.join(10)
    assert worker.done and worker.view.state == "failed"
    assert worker.view.error.code == "record_not_found"
    assert not worker.directory.exists()
