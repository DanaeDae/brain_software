import multiprocessing as mp
import time

import pyedflib
import pytest
from export_support import make_record

from eeg_backend.domain.exports import ExportLimits
from eeg_backend.exports.worker import ExportWorkerConfig, export_worker_main


def launch(source, path, fmt="edf"):
    context = mp.get_context("spawn")
    child_commands, commands = context.Pipe(duplex=False)
    events, child_events = context.Pipe(duplex=False)
    config = ExportWorkerConfig(
        job_id="test", source=source, format=fmt, destination=path, limits=ExportLimits()
    )
    process = context.Process(
        target=export_worker_main, args=(config, child_commands, child_events)
    )
    process.start()
    child_commands.close()
    child_events.close()
    return process, commands, events


def receive(process, commands, events):
    messages = []
    deadline = time.monotonic() + 15
    try:
        while time.monotonic() < deadline:
            if events.poll(0.1):
                try:
                    message = events.recv()
                except EOFError:
                    break
                messages.append(message)
                if message["type"] in {"ready", "failed", "cancelled"}:
                    break
        process.join(5)
        assert not process.is_alive()
        return messages
    finally:
        if process.is_alive():
            process.kill()
            process.join()
        commands.close()
        events.close()


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
def test_worker_writes_both_formats(tmp_path, fmt):
    source = make_record(tmp_path / "source", 251)
    path = tmp_path / f"out.{fmt}"
    messages = receive(*launch(source, path, fmt))
    assert messages[-1]["type"] == "ready"
    with pyedflib.EdfReader(str(path)) as reader:
        assert reader.getNSamples().tolist() == [251, 251]
    progress = [item["progress"] for item in messages if item["type"] == "progress"]
    assert progress == sorted(progress)


@pytest.mark.parametrize("disconnect", [False, True])
def test_cancel_or_parent_disconnect_exits(tmp_path, disconnect):
    source = make_record(tmp_path / "source", 10000)
    process, commands, events = launch(source, tmp_path / "out.edf")
    if disconnect:
        commands.close()
    else:
        commands.send("cancel")
    messages = receive(process, commands, events)
    assert not messages or messages[-1]["type"] == "cancelled"
    assert not (tmp_path / "out.edf").exists()
    assert (source.recording_dir / "samples.bin").is_file()


def test_disk_error_removes_only_derived_file(tmp_path):
    source = make_record(tmp_path / "source", 10)
    path = tmp_path / "occupied.edf"
    path.write_bytes(b"existing")
    messages = receive(*launch(source, path))
    assert messages[-1]["type"] == "failed"
    assert path.read_bytes() == b"existing"
