"""Exercise archive naming, live quota, failure, and cancellation at worker boundaries."""

from zipfile import ZipFile

import pytest
from export_support import make_record

from eeg_backend.domain.exports import ExportLimits
from eeg_backend.exports.worker import ExportWorkerConfig, export_worker_main


class Commands:
    def __init__(self):
        self.stop = False

    def poll(self):
        return self.stop

    def recv(self):
        self.stop = False
        return "cancel"

    def close(self):
        pass


class Events:
    def __init__(self, commands, *, cancel_stage=None):
        self.messages = []
        self.commands, self.cancel_stage = commands, cancel_stage

    def send(self, message):
        self.messages.append(message)
        if message.get("stage") == self.cancel_stage:
            self.commands.stop = True

    def close(self):
        pass


def worker(tmp_path, *, limits=None, cancel_stage=None, corrupt=False):
    source = make_record(tmp_path / "records", 250, source_type="ab32_test")
    source.eeg_number = "../../AB32-TEST unsafe/name"
    other = source.model_copy(update={"record_id": 2})
    if corrupt:
        # Source scanning must fail without publishing the archive or changing input files.
        (source.recording_dir / "samples.bin").write_bytes(b"broken")
    output = tmp_path / "exports"
    output.mkdir()
    raw = {p: p.read_bytes() for p in source.recording_dir.iterdir() if p.is_file()}
    commands = Commands()
    events = Events(commands, cancel_stage=cancel_stage)
    config = ExportWorkerConfig(
        job_id="test",
        source=source,
        sources=[source, other],
        format="edf",
        destination=output / "result.zip",
        limits=limits or ExportLimits(),
    )
    export_worker_main(config, commands, events)
    assert all(p.read_bytes() == data for p, data in raw.items())
    return config, events.messages


def test_repeated_raw_source_and_colliding_unsafe_numbers_are_flat_and_unique(tmp_path):
    config, messages = worker(tmp_path)
    assert messages[-1]["type"] == "ready"
    with ZipFile(config.destination) as archive:
        assert archive.namelist() == ["AB32-TEST_unsafe_name.edf", "AB32-TEST_unsafe_name-2.edf"]
        for name in archive.namelist():
            assert (
                "/" not in name and "\\" not in name and archive.read(name).startswith(b"0       ")
            )
    progress = [m for m in messages if m["type"] == "progress"]
    assert any(m["stage"] == "packing" for m in progress)
    assert [m["progress"] for m in progress] == sorted(m["progress"] for m in progress)
    assert progress[-1]["completed_count"] == 2
    assert list(config.destination.parent.iterdir()) == [config.destination]


@pytest.mark.parametrize("stage", ["validating", "packing"])
def test_cancel_conversion_or_packing_removes_archive_and_member(tmp_path, stage):
    config, messages = worker(tmp_path, cancel_stage=stage)
    assert messages[-1]["type"] == "cancelled"
    assert not list(config.destination.parent.iterdir())


def test_corrupt_source_cleans_archive_partial_and_never_publishes(tmp_path):
    config, messages = worker(tmp_path, corrupt=True)
    assert messages[-1]["type"] == "failed"
    assert messages[-1]["code"] == "integrity_failed"
    assert not list(config.destination.parent.iterdir())


def test_member_and_archive_quota_failure_cleans_everything(tmp_path):
    config, messages = worker(tmp_path, limits=ExportLimits(max_bytes=12000))
    assert messages[-1]["type"] == "failed"
    assert messages[-1]["code"] == "insufficient_space"
    assert not list(config.destination.parent.iterdir())


def test_archive_enforces_live_quota_even_if_converter_underestimates(tmp_path, monkeypatch):
    from eeg_backend.exports import writer

    original = writer.convert_record

    def underestimated(*args, limits, **kwargs):
        return original(
            *args, limits=limits.model_copy(update={"max_bytes": 1024 * 1024}), **kwargs
        )

    monkeypatch.setattr(writer, "convert_record", underestimated)
    config, messages = worker(tmp_path, limits=ExportLimits(max_bytes=5000))
    assert messages[-1]["type"] == "failed"
    assert messages[-1]["code"] == "insufficient_space"
    assert not list(config.destination.parent.iterdir())
