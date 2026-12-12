import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_acquisition_sessions import prepare_ready, stop_and_wait
from test_acquisition_sessions import setup as acquisition_setup

from eeg_backend.domain.acquisition import AcquisitionError
from eeg_backend.infrastructure.persistence.database import build_engine
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Examination,
    IdentityConfiguration,
    IdentitySequence,
)

setup = acquisition_setup


def timestamp(value):
    return int(datetime.fromisoformat(value).timestamp())


def allocate(engine, started_at):
    from eeg_backend.application.examination_numbers import allocate_examination_number

    with Session(engine) as db:
        db.execute(text("BEGIN IMMEDIATE"))
        code = allocate_examination_number(db, started_at)
        db.commit()
        return code


def test_number_uses_beijing_start_date_and_daily_global_sequence(setup):
    _, _, engine, _ = setup
    assert allocate(engine, timestamp("2026-11-18T15:59:59Z")) == "EX-20261118-0001"
    assert allocate(engine, timestamp("2026-11-18T15:59:59Z")) == "EX-20261118-0002"
    assert allocate(engine, timestamp("2026-11-18T16:00:00Z")) == "EX-20261119-0001"
    # A clock correction back into a previously used day cannot reissue its numbers.
    assert allocate(engine, timestamp("2026-11-18T15:59:58Z")) == "EX-20261118-0003"


def test_number_reservation_persists_after_engine_restart(setup):
    _, _, engine, settings = setup
    now = timestamp("2026-11-18T12:00:00+08:00")
    assert allocate(engine, now) == "EX-20261118-0001"
    restarted = build_engine(settings)
    try:
        assert allocate(restarted, now) == "EX-20261118-0002"
    finally:
        restarted.dispose()


def test_independent_database_connections_cannot_reserve_duplicate_numbers(setup):
    _, _, engine, settings = setup
    other = build_engine(settings)
    now = timestamp("2026-11-18T12:00:00+08:00")
    try:
        with ThreadPoolExecutor(6) as pool:
            numbers = list(pool.map(lambda n: allocate(engine if n % 2 else other, now), range(12)))
        assert sorted(numbers) == [f"EX-20261118-{n:04d}" for n in range(1, 13)]
    finally:
        other.dispose()


def test_reservation_skips_existing_deleted_records_and_failed_sessions(setup):
    _, request, engine, _ = setup
    with Session(engine) as db:
        old = Examination(
            patient_id=request.patient_id, device_name="历史设备", eeg_number="EX-20261118-0004",
            recorded_at=1, duration_seconds=1, channel_count=16, sample_rate=250,
            filename="old.edf", storage_key="old.edf", size_bytes=1, deleted_at=1,
        )
        db.add(old)
        db.add(AcquisitionSession(
            id=str(uuid4()), owner_id=1, patient_id=request.patient_id, device_id=request.device_id,
            request_key=str(uuid4()), state="failed", created_at=1,
            examination_code="EX-20261118-0006",
        ))
        db.commit()
        old_id = old.id
    assert allocate(engine, timestamp("2026-11-18T12:00:00+08:00")) == "EX-20261118-0007"
    with Session(engine) as db:
        old = db.get(Examination, old_id)
        assert (old.eeg_number, old.filename, old.storage_key) == (
            "EX-20261118-0004", "old.edf", "old.edf",
        )


def test_9999_is_last_number_and_next_start_is_rejected_without_side_effects(setup, monkeypatch):
    from eeg_backend.application import acquisition

    manager, request, engine, _ = setup
    # Use a fixed Beijing date for both allocator and acquisition start.
    now = timestamp("2026-11-18T12:00:00+08:00")
    day = "20261118"
    with Session(engine) as db:
        node = db.get(IdentityConfiguration, 1)
        db.add(IdentitySequence(node_uid=node.node_uid, day=day, kind="E", next_value=9998))
        db.commit()
    assert allocate(engine, now) == "EX-20261118-9999"
    with pytest.raises(AcquisitionError, match="当天检查号已用尽") as result:
        allocate(engine, now)
    assert result.value.status == 409
    # Testing the real start boundary also checks that no worker command is sent.
    monkeypatch.setattr(acquisition, "time", SimpleNamespace(
        time=lambda: now, monotonic=time.monotonic, sleep=time.sleep,
    ))
    prepared = prepare_ready(manager, request)
    with pytest.raises(AcquisitionError, match="当天检查号已用尽"):
        manager.start(1, prepared.id)
    current = manager.get(1, prepared.id)
    assert (current.state, current.started_at, current.examination_code) == ("ready", None, None)
    stop_and_wait(manager, prepared.id, "cancelled")
    with Session(engine) as db:
        assert db.scalar(
            select(IdentitySequence.next_value).where(IdentitySequence.day == day)
        ) == 9999
