import multiprocessing as mp
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_acquisition_sessions import recorded, setup  # noqa: F401

from eeg_backend.application.exports import ExportManager
from eeg_backend.domain.exports import ExportError, ExportLimits, ExportRequest
from eeg_backend.infrastructure.persistence.models import Examination


@pytest.fixture
def exports(setup):  # noqa: F811
    acquisition, request, engine, settings = setup
    recorded(acquisition, request)
    with Session(engine) as db:
        rid = db.scalar(select(Examination.id))
    manager = ExportManager(engine, settings)
    yield manager, request.patient_id, rid, engine, settings
    manager.shutdown()


def values(fmt="edf", key=None):
    return ExportRequest(format=fmt, request_key=key or uuid4())


def finish(manager, job, owner=1, *, namespace="desktop"):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        view = manager.get(owner, job.job_id, namespace=namespace)
        if view.state not in {"validating", "scanning", "writing", "verifying"}:
            return view
        time.sleep(0.02)
    pytest.fail("export did not terminate")


def test_same_request_spawns_once(exports):
    manager, pid, rid, *_ = exports
    request = values()
    events = []
    manager.diagnostics = SimpleNamespace(
        record=lambda code, **fields: events.append((code, fields)),
    )
    with ThreadPoolExecutor(2) as pool:
        jobs = list(pool.map(lambda _: manager.create(1, pid, rid, request), range(2)))
    assert jobs[0].job_id == jobs[1].job_id
    assert finish(manager, jobs[0]).state == "ready"
    [(code, details)] = events
    assert code == "export_completed"
    assert details["worker_start_ms"] >= 0
    assert details["elapsed_ms"] >= details["execution_ms"] >= 0
    assert len(details["export_diagnostic_id"]) == 32
    assert details["export_diagnostic_id"] != jobs[0].job_id.replace("-", "")


def test_request_key_different_format_conflicts(exports):
    manager, pid, rid, *_ = exports
    request = values()
    manager.create(1, pid, rid, request)
    with pytest.raises(ExportError, match="请求键") as error:
        manager.create(1, pid, rid, values("bdf", request.request_key))
    assert error.value.code == "request_key_conflict"


def test_single_global_slot_and_cancel(exports):
    manager, pid, rid, *_ = exports
    job = manager.create(1, pid, rid, values())
    with pytest.raises(ExportError) as error:
        manager.create(1, pid, rid, values("bdf"))
    assert error.value.code == "export_busy"
    cancelled = manager.cancel(1, job.job_id)
    assert cancelled.state == "cancelled"
    with pytest.raises(ExportError) as error:
        manager.get(1, job.job_id)
    assert error.value.status == 404
    worker = manager.jobs.get(job.job_id)
    if worker is not None:
        worker.thread.join(5)
    manager.cleanup()
    assert not (manager.root / job.job_id).exists()


def test_shared_source_but_private_export_job(exports):
    manager, pid, rid, *_ = exports
    job = manager.create(2, pid, rid, values())
    for action in (manager.get, manager.cancel, manager.acquire_download):
        with pytest.raises(ExportError) as error:
            action(1, job.job_id)
        assert error.value.status == 403


def test_delete_during_conversion_discards_result(exports):
    manager, pid, rid, engine, _ = exports
    job = manager.create(1, pid, rid, values())
    with Session(engine) as db:
        db.get(Examination, rid).deleted_at = 1
        db.commit()
    assert finish(manager, job).state == "failed"
    assert manager.cancel(1, job.job_id).state == "cancelled"
    with pytest.raises(ExportError) as error:
        manager.get(1, job.job_id)
    assert error.value.status == 404


def test_timeout_from_reservation(exports):
    manager, pid, rid, *_ = exports
    now = [0.0]
    manager.clock = lambda: now[0]
    job = manager.create(1, pid, rid, values())
    now[0] = 901
    manager.cleanup()
    assert manager.get(1, job.job_id).error.code == "export_timeout"


def test_disk_and_2gib_quota(exports):
    manager, pid, rid, *_ = exports
    manager.limits = ExportLimits(max_bytes=1)
    with pytest.raises(ExportError) as error:
        manager.create(1, pid, rid, values())
    assert error.value.code == "insufficient_space"


def test_ttl_does_not_delete_download_lease(exports):
    manager, pid, rid, *_ = exports
    job = manager.create(1, pid, rid, values())
    assert finish(manager, job).state == "ready"
    lease = manager.acquire_download(1, job.job_id)
    manager.clock = lambda: time.monotonic() + 901
    manager.cleanup()
    assert lease.path.is_file()
    with pytest.raises(ExportError):
        manager.acquire_download(1, job.job_id)
    worker = manager.jobs[job.job_id]
    lease.release()
    worker.thread.join(5)
    manager.cleanup()
    assert not lease.path.exists()


def test_restart_forgets_jobs_and_cleans_only_exports(exports):
    manager, pid, rid, engine, settings = exports
    job = manager.create(1, pid, rid, values())
    assert finish(manager, job).state == "ready"
    manager.shutdown()
    new = ExportManager(engine, settings)
    try:
        with pytest.raises(ExportError):
            new.get(1, job.job_id)
        assert list((settings.data_dir / "records").glob("*/manifest.json"))
        assert not list((settings.data_dir / "exports").glob("*/*"))
    finally:
        new.shutdown()


def test_first_download_release_retires_and_deletes_without_waiting_for_ttl(exports):
    manager, pid, rid, _, settings = exports
    raw = {
        path: path.read_bytes()
        for path in (settings.data_dir / "records").glob("*/*") if path.is_file()
    }
    job = manager.create(1, pid, rid, values())
    assert finish(manager, job).state == "ready"
    manager.jobs[job.job_id].thread.join(5)
    lease = manager.acquire_download(1, job.job_id)
    assert lease.path.read_bytes().startswith(b"0       ")
    lease.release()
    lease.release()  # Repeated disconnect/finally cleanup must be harmless.
    for action in (manager.get, manager.acquire_download):
        with pytest.raises(ExportError) as error:
            action(1, job.job_id)
        assert error.value.status == 404
    assert not lease.path.exists()
    assert job.job_id not in manager.jobs
    assert all(path.read_bytes() == data for path, data in raw.items())


def test_ready_cancel_retires_but_preserves_all_active_streams(exports):
    manager, pid, rid, *_ = exports
    job = manager.create(1, pid, rid, values())
    assert finish(manager, job).state == "ready"
    manager.jobs[job.job_id].thread.join(5)
    first = manager.acquire_download(1, job.job_id)
    second = manager.acquire_download(1, job.job_id)
    cancelled = manager.cancel(1, job.job_id)
    assert cancelled.state == "cancelled"
    assert cancelled.filename is None and cancelled.size_bytes is None and cancelled.sha256 is None
    for action in (manager.get, manager.acquire_download):
        with pytest.raises(ExportError) as error:
            action(1, job.job_id)
        assert error.value.status == 404
    assert first.path.read_bytes()
    first.release()
    assert second.path.read_bytes()
    second.release()
    assert not second.path.exists()


def test_retired_file_waits_for_worker_reaping_before_deletion(exports, monkeypatch):
    manager, pid, rid, *_ = exports
    reaping, resume = Event(), Event()
    original_join = mp.process.BaseProcess.join

    def wait_for_reaping(process, timeout=None):
        original_join(process, timeout)
        reaping.set()
        assert resume.wait(10)

    monkeypatch.setattr(mp.process.BaseProcess, "join", wait_for_reaping)
    try:
        job = manager.create(1, pid, rid, values())
        assert finish(manager, job).state == "ready"
        assert reaping.wait(5)
        worker = manager.jobs[job.job_id]
        assert not worker.done
        lease = manager.acquire_download(1, job.job_id)
        lease.release()
        manager.cleanup()
        assert lease.path.is_file()
        with pytest.raises(ExportError) as error:
            manager.get(1, job.job_id)
        assert error.value.status == 404
    finally:
        resume.set()
    worker.thread.join(5)
    assert not lease.path.exists()


def test_cleanup_disk_error_does_not_restore_access_to_a_cancelled_result(exports, monkeypatch):
    manager, pid, rid, *_ = exports
    job = manager.create(1, pid, rid, values())
    assert finish(manager, job).state == "ready"
    manager.jobs[job.job_id].thread.join(5)
    original_remove = manager._remove
    locked = [True]

    def transient_failure(directory):
        if locked[0]:
            raise OSError("temporarily locked")
        return original_remove(directory)

    monkeypatch.setattr(manager, "_remove", transient_failure)
    assert manager.cancel(1, job.job_id).state == "cancelled"
    with pytest.raises(ExportError) as error:
        manager.get(1, job.job_id)
    assert error.value.status == 404
    locked[0] = False
    manager.cleanup()
    assert not (manager.root / job.job_id).exists()


def test_release_and_cancel_race_never_leaves_a_reusable_result(exports):
    manager, pid, rid, *_ = exports
    job = manager.create(1, pid, rid, values())
    assert finish(manager, job).state == "ready"
    manager.jobs[job.job_id].thread.join(5)
    lease = manager.acquire_download(1, job.job_id)

    def cancel():
        try:
            assert manager.cancel(1, job.job_id).state == "cancelled"
        except ExportError as error:
            assert error.status == 404

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(cancel), pool.submit(lease.release)]
        for future in futures:
            future.result()
    assert not lease.path.exists()
    with pytest.raises(ExportError):
        manager.get(1, job.job_id)


def test_cancelled_worker_cleanup_error_releases_the_slot_and_retries(exports, monkeypatch):
    manager, pid, rid, *_ = exports
    original_remove = manager._remove
    attempts = []

    def transient_failure(directory):
        attempts.append(directory)
        if len(attempts) == 1:
            raise OSError("temporarily locked")
        return original_remove(directory)

    monkeypatch.setattr(manager, "_remove", transient_failure)
    job = manager.create(1, pid, rid, values())
    worker = manager.jobs[job.job_id]
    assert manager.cancel(1, job.job_id).state == "cancelled"
    worker.thread.join(5)
    assert worker.done and manager.active is None
    manager.cleanup()
    assert not worker.directory.exists()


def test_cancel_ready_without_a_lease_discards_the_file_immediately(exports):
    manager, pid, rid, *_ = exports
    job = manager.create(1, pid, rid, values())
    assert finish(manager, job).state == "ready"
    manager.jobs[job.job_id].thread.join(5)
    directory = manager.root / job.job_id
    assert directory.is_dir()
    assert manager.cancel(1, job.job_id).state == "cancelled"
    assert not directory.exists()
    with pytest.raises(ExportError) as error:
        manager.get(1, job.job_id)
    assert error.value.status == 404


def test_integration_result_retains_its_private_explicit_discard_lifecycle(exports):
    manager, pid, rid, *_ = exports
    namespace = "integration:test-generation"
    job = manager.create(1, pid, rid, values(), namespace=namespace)
    assert finish(manager, job, namespace=namespace).state == "ready"
    manager.jobs[job.job_id].thread.join(5)
    for _ in range(2):
        lease = manager.acquire_download(1, job.job_id, namespace=namespace)
        assert lease.path.read_bytes()
        lease.release()
        assert manager.get(1, job.job_id, namespace=namespace).state == "ready"
    manager.discard(1, job.job_id, namespace=namespace)
    assert not lease.path.exists()
    with pytest.raises(ExportError):
        manager.get(1, job.job_id, namespace=namespace)


def test_quota_scan_tolerates_atomic_partial_rename(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    path = tmp_path / "result.edf.partial"
    path.write_bytes(b"data")
    manager = object.__new__(ExportManager)
    manager.jobs = {"one": SimpleNamespace(directory=tmp_path)}
    original = Path.stat
    calls = []

    def renamed(candidate, *args, **kwargs):
        if candidate == path:
            calls.append(True)
            if len(calls) == 2:
                raise FileNotFoundError("atomic rename completed")
        return original(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", renamed)
    assert manager._used() == 0
