"""Exercise the frozen exporter with disposable data; never open the installed database."""

import argparse
import hashlib
import http.cookiejar
import json
import math
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from uuid import uuid4

import edfio
import numpy as np
import psutil
import pyedflib
from eeg_backend.domain.exports import ExportLimits, ExportSource
from eeg_backend.exports.reader import inspect_record
from eeg_backend.infrastructure.persistence.database import build_engine
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Device,
    Examination,
    Patient,
    User,
)
from eeg_backend.runtime.settings import Settings
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]


def digest(root):
    result = {}
    for path in root.iterdir():
        if not path.is_file():
            continue
        with path.open("rb") as file:
            result[path.name] = hashlib.file_digest(file, "sha256").hexdigest()
    return result


class FrozenService:
    def __init__(self, exe, data):
        self.exe, self.data = exe, data
        self.env = {
            **os.environ,
            "EEG_DATA_DIR": str(data),
            "PATH": str(Path(os.environ["SYSTEMROOT"]) / "System32"),
        }
        self.env.pop("PYTHONPATH", None)
        self.env.pop("PYTHONHOME", None)
        self.process = None
        self.log = None
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def call(self, path, body=None, method=None, attachment=None):
        headers = {"X-EEG-Client": "desktop", "Origin": "http://127.0.0.1:5173"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api{path}",
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
            method=method,
        )
        with self.opener.open(request, timeout=30) as response:
            if attachment:
                with attachment.open("wb") as file:
                    shutil.copyfileobj(response, file, length=1024**2)
                return response.headers["Content-Disposition"]
            raw = response.read()
            return json.loads(raw) if raw else None

    def start(self):
        self.log = (self.data / "service.log").open("ab")
        self.process = subprocess.Popen(
            [str(self.exe), "serve", "--port", str(self.port)],
            env=self.env,
            stdout=self.log,
            stderr=self.log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("frozen service exited; see isolated service.log")
            try:
                self.call("/health")
                self.call(
                    "/auth/login", {"username": "smoketest", "password": "Smoke123456"}
                )
                return
            except (OSError, ValueError):
                time.sleep(0.1)
        raise TimeoutError("service startup")

    def children(self):
        return [
            p
            for p in psutil.Process(self.process.pid).children(recursive=True)
            if p.name().lower() != "conhost.exe"
        ]

    def memory(self):
        total = 0
        for process in [psutil.Process(self.process.pid), *self.children()]:
            try:
                total += process.memory_info().rss
            except psutil.NoSuchProcess:
                pass
        return total

    def stop(self):
        if self.process is None:
            return
        children = self.children() if self.process.poll() is None else []
        self.process.kill()
        self.process.wait(10)
        _, alive = psutil.wait_procs(children, timeout=5)
        if alive:
            for child in alive:
                child.kill()
            raise AssertionError(
                f"orphan workers after parent exit: {[p.pid for p in alive]}"
            )
        if self.log:
            self.log.close()
        self.process = None


def import_test_record(data, original):
    manifest = json.loads((original / "manifest.json").read_text(encoding="utf-8"))
    pid = manifest["snapshot"]["patient_id"]
    source = ExportSource(
        record_id=1,
        patient_id=pid,
        session_id=manifest["session_id"],
        recording_dir=original,
        source_type="synthetic",
    )
    scan = inspect_record(source, ExportLimits(), lambda *_: None, lambda: False)
    target = data / "records" / source.session_id
    shutil.copytree(original, target)
    rate = scan.descriptor.sample_rate_hz
    channels = len(scan.descriptor.channels)
    started = int(scan.first_timestamp)
    duration = math.ceil(scan.sample_count / rate)
    device_snapshot = manifest["snapshot"]["device_snapshot"]
    engine = build_engine(Settings(data_dir=data))
    try:
        with Session(engine) as db, db.begin():
            owner = db.scalars(select(User).where(User.username == "smoketest")).one()
            device = Device(
                name=device_snapshot["name"],
                device_type="brainflow_synthetic",
                channel_count=channels,
                default_sample_rate=rate,
                created_at=started,
                updated_at=started,
                disabled_at=started,
            )
            db.add(device)
            db.add(
                Patient(
                    id=pid,
                    name="导出合成长记录",
                    birth_date=date(2000, 1, 1),
                    sex="unknown",
                    created_at=int(time.time()),
                )
            )
            db.flush()
            db.add(
                AcquisitionSession(
                    id=source.session_id,
                    owner_id=owner.id,
                    patient_id=pid,
                    device_id=device.id,
                    request_key=str(uuid4()),
                    state="completed",
                    descriptor=manifest["descriptor"],
                    snapshot=manifest["snapshot"],
                    sample_count=scan.sample_count,
                    created_at=started,
                    started_at=started,
                    ended_at=started + duration,
                )
            )
            db.add(
                Examination(
                    patient_id=pid,
                    acquisition_session_id=source.session_id,
                    source_type=source.source_type,
                    device_name=device.name,
                    eeg_number="SIM-" + source.session_id,
                    recorded_at=started,
                    duration_seconds=duration,
                    channel_count=channels,
                    sample_rate=rate,
                    filename=source.session_id + ".eegrecord.zip",
                    storage_key=source.session_id,
                    size_bytes=sum(p.stat().st_size for p in target.iterdir()),
                    device_id=device.id,
                    device_snapshot=device_snapshot,
                )
            )
    finally:
        engine.dispose()


def load_test_record(data, source_record):
    if source_record:
        import_test_record(data, source_record)
    else:
        subprocess.run(
            [sys.executable, "-m", "backend.tests.playback_fixture", "--owner", "smoketest"],
            cwd=ROOT,
            env={**os.environ, "EEG_DATA_DIR": str(data)},
            check=True,
            timeout=60,
        )
    engine = build_engine(Settings(data_dir=data))
    try:
        with Session(engine) as db:
            examination = db.scalars(
                select(Examination).order_by(Examination.recorded_at.desc()).limit(1)
            ).one()
            record = {"id": examination.id, "patient_id": examination.patient_id}
            directory = data / "records" / examination.storage_key
    finally:
        engine.dispose()
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    return record, manifest, directory


def check_export(path, original, manifest, fmt):
    n = manifest["sample_count"]
    fs = manifest["descriptor"]["sample_rate_hz"]
    channels = len(manifest["descriptor"]["channels"])
    raw = np.memmap(
        original / "samples.bin", dtype="<f8", mode="r", shape=(n, channels)
    )
    maximum_error, maximum_bound = 0.0, 0.0
    with pyedflib.EdfReader(str(path)) as reader:
        assert reader.getNSamples().tolist() == [n] * channels
        assert reader.getSampleFrequencies().tolist() == [fs] * channels
        onsets, _, texts = reader.readAnnotations()
        assert "SYNTHETIC" in texts
        parts = sorted(
            (int(text[8:14]), text[22:])
            for text in texts
            if text.startswith("M000001:")
        )
        metadata = json.loads("".join(text for _, text in parts))
        assert metadata["patient"]["name"]
        assert metadata["source_type"] == "synthetic"
        assert metadata["device"]["name"]
        events = [
            json.loads(line)
            for line in (original / "events.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        for marker in events:
            text = f"MARKER={float(marker['value'])!r}"
            assert any(
                abs(onsets[i] - marker["sample_index"] / fs) < 1e-4
                for i, value in enumerate(texts)
                if value == text
            )
        for channel in range(channels):
            assert reader.getPhysicalDimension(channel) == "uV"
            bound = (
                (
                    reader.getPhysicalMaximum(channel)
                    - reader.getPhysicalMinimum(channel)
                )
                / (
                    reader.getDigitalMaximum(channel)
                    - reader.getDigitalMinimum(channel)
                )
                / 2
            )
            maximum_bound = max(maximum_bound, bound)
            for first in range(0, n, 32768):
                actual = reader.readSignal(
                    channel, start=first, n=min(32768, n - first)
                )
                error = np.max(
                    np.abs(actual - raw[first : first + len(actual), channel])
                )
                assert error <= bound + 1e-9, (channel, error, bound)
                maximum_error = max(maximum_error, float(error))
    independent = (edfio.read_edf if fmt == "edf" else edfio.read_bdf)(path)
    assert all(
        len(signal.data) == n and signal.sampling_frequency == fs
        for signal in independent.signals
    )
    assert any("SYNTHETIC" == annotation.text for annotation in independent.annotations)
    assert independent.starttime.microsecond % 100 == 0
    return {
        "samples": n,
        "channels": channels,
        "sample_rate": fs,
        "size_bytes": path.stat().st_size,
        "maximum_error_uV": maximum_error,
        "maximum_half_step_uV": maximum_bound,
        "records": independent.num_data_records,
    }


def start_export(service, record, fmt):
    endpoint = f"/patients/{record['patient_id']}/records/{record['id']}/exports"
    body = {"format": fmt, "request_key": str(uuid4())}
    deadline = time.monotonic() + 10
    while True:
        try:
            return service.call(endpoint, body)
        except urllib.error.HTTPError as error:
            with error:
                if error.code != 409 or json.load(error).get("code") != "export_busy":
                    raise
            if time.monotonic() >= deadline:
                raise TimeoutError("the previous export worker did not release its slot") from error
            time.sleep(0.1)


def export(service, record, manifest, original, fmt):
    started = time.monotonic()
    baseline = service.memory()
    peak = baseline
    job = start_export(service, record, fmt)
    deadline = time.monotonic() + 900
    while (
        job["state"] not in {"ready", "failed", "cancelled"}
        and time.monotonic() < deadline
    ):
        peak = max(peak, service.memory())
        time.sleep(0.05)
        job = service.call("/exports/" + job["job_id"])
    assert job["state"] == "ready", job
    path = service.data / ("下载 验证." + fmt)
    disposition = service.call(
        "/exports/" + job["job_id"] + "/download", attachment=path
    )
    assert f".{fmt}" in disposition
    result = check_export(path, original, manifest, fmt)
    result.update(
        format=fmt,
        seconds=round(time.monotonic() - started, 3),
        baseline_rss_bytes=baseline,
        peak_rss_bytes=peak,
    )
    return result


def smoke(exe, data, source_record=None):
    if source_record:
        allowed = ROOT / ".runtime-tools"
        if not source_record.resolve().is_relative_to(allowed.resolve()):
            raise ValueError(
                "source-record must be a synthetic test inside repository .runtime-tools"
            )
    data.mkdir(parents=True, exist_ok=False)
    service = FrozenService(exe, data)
    subprocess.run(
        [str(exe), "init-db"],
        env=service.env,
        check=True,
        timeout=30,
        capture_output=True,
    )
    with sqlite3.connect(data / "app.sqlite3") as db:
        db.execute(
            "INSERT INTO users(username,password_hash,is_active,failed_attempts,locked_until) VALUES (?,?,1,0,0)",
            ("smoketest", PasswordHash.recommended().hash("Smoke123456")),
        )
    before = digest(source_record) if source_record else None
    record, manifest, original = load_test_record(data, source_record)
    original_digest = digest(original)
    try:
        service.start()
        results = [
            export(service, record, manifest, original, fmt) for fmt in ("edf", "bdf")
        ]
        crash_stages = ["writing", "verifying"] if source_record else ["startup"]
        for stage in crash_stages:
            job = start_export(service, record, "edf")
            if stage != "startup":
                deadline = time.monotonic() + 60
                while job["stage"] != stage and time.monotonic() < deadline:
                    assert job["state"] not in {"ready", "failed", "cancelled"}, job
                    time.sleep(0.02)
                    job = service.call("/exports/" + job["job_id"])
                assert job["stage"] == stage
            service.stop()
            service.start()
            try:
                service.call("/exports/" + job["job_id"])
            except urllib.error.HTTPError as error:
                assert error.code == 404
            else:
                raise AssertionError("restart retained an old export job")
        assert not list((data / "exports").glob("*/*"))
        assert digest(original) == original_digest
        if source_record:
            assert digest(source_record) == before
        report = {
            "status": "passed",
            "exports": results,
            "source_unchanged": True,
            "restart_job_status": 404,
            "orphan_workers": 0,
            "forced_exit_stages": crash_stages,
            "edf_browser_manual_check": "not run; independent edfio readback passed",
        }
        (data / "result.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report))
    finally:
        service.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend-exe", required=True, type=Path)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--source-record", type=Path)
    args = parser.parse_args()
    import ctypes

    if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000003):
        raise OSError("validation awake request failed")
    try:
        smoke(
            args.backend_exe.resolve(),
            args.data_dir.resolve(),
            args.source_record.resolve() if args.source_record else None,
        )
    finally:
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
