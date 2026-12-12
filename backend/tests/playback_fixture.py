"""Test-only historical fixtures using the production recording format."""

import shutil
import time
from uuid import uuid4

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from eeg_backend.acquisition.recording import RecordingWriter, recover_recording
from eeg_backend.application.patients import create_patient
from eeg_backend.domain.acquisition import DeviceDescriptor, SampleBatch
from eeg_backend.domain.patients import PatientInput
from eeg_backend.infrastructure.persistence.database import build_engine
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Device,
    Examination,
    Patient,
    User,
)

CHANNELS = [
    "Fp1",
    "Fp2",
    "F3",
    "F4",
    "C3",
    "C4",
    "P3",
    "P4",
    "O1",
    "O2",
    "F7",
    "F8",
    "T3",
    "T4",
    "Fz",
    "Cz",
    "Pz",
    "Oz",
    "FC1",
    "FC2",
    "CP1",
    "CP2",
    "FC5",
    "FC6",
    "CP5",
    "CP6",
    "TP9",
    "TP10",
    "AF3",
    "AF4",
    "PO3",
    "PO4",
]
CONFIGURATIONS = ((8, 250, 8, 90), (16, 500, 12, 180), (32, 1000, 24, 60))


def seed_playback_examinations(settings, username: str, *, configurations=CONFIGURATIONS) -> int:
    engine = build_engine(settings)
    root = settings.data_dir.expanduser().resolve() / "records"
    created = []
    writer = None
    try:
        with Session(engine) as db:
            owner = db.scalar(
                select(User).where(User.username == username, User.is_active.is_(True))
            )
            if owner is None:
                raise ValueError("请指定已有的启用账号")
            patient = db.scalar(
                select(Patient).where(Patient.deleted_at.is_(None)).order_by(Patient.id)
            )
            if patient is None:
                detail = create_patient(
                    db, PatientInput(name="回放演示患者", birth_date="1990-01-01", sex="unknown")
                )
                patient = db.get(Patient, detail.id)
            db.commit()
            db.execute(text("BEGIN IMMEDIATE"))
            device = db.scalar(select(Device).where(Device.name == "回放演示模拟设备"))
            now = int(time.time())
            if device is None:
                device = Device(
                    name="回放演示模拟设备",
                    device_type="brainflow_synthetic",
                    channel_count=32,
                    default_sample_rate=500,
                    created_at=now,
                    updated_at=now,
                )
                db.add(device)
                db.flush()
            for number, (channels, rate, gain, seconds) in enumerate(configurations, 1):
                legacy_number = f"SIMPLAY-{owner.id}-{number:02d}"
                existing = db.scalar(
                    select(Examination)
                    .outerjoin(AcquisitionSession)
                    .where(
                        (Examination.eeg_number == legacy_number)
                        | (
                            AcquisitionSession.snapshot["demo_identity"].as_string()
                            == legacy_number
                        )
                    )
                )
                if existing is not None:
                    if recover_recording(root / existing.storage_key).summary is None:
                        raise ValueError("已有回放演示记录校验失败，请检查记录")
                    continue
                eeg_number = legacy_number
                identity = str(uuid4())
                descriptor = DeviceDescriptor(
                    device_identity={"name": device.name, "generator": "artificial-rhythms-v1"},
                    channels=[
                        {"id": f"CH{i + 1}", "name": name, "unit": "µV"}
                        for i, name in enumerate(CHANNELS[:channels])
                    ],
                    sample_rate_hz=rate,
                    timestamp_source="host_receive",
                )
                started = now - seconds - number * 60
                snapshot = {
                    "demo_identity": legacy_number,
                    "patient_id": patient.id,
                    "gain": gain,
                    "sample_rate": rate,
                    "channel_count": channels,
                    "device_id": device.id,
                    "device_snapshot": {"name": device.name},
                }
                writer = RecordingWriter(root, identity, descriptor, snapshot)
                created.append(writer.path)
                rng = np.random.default_rng(20261104 + number)
                # Artificial rhythms/ocular-like transients, not clinical or measured EEG.
                for start in range(0, seconds * rate, rate):
                    t = np.arange(start, start + rate) / rate
                    values = []
                    for channel in range(channels):
                        phase = channel * 0.37
                        alpha = (
                            38
                            * (1 + 0.3 * np.sin(0.25 * t))
                            * np.sin(2 * np.pi * (9 + channel % 4 * 0.5) * t + phase)
                        )
                        theta = 18 * np.sin(2 * np.pi * 5 * t + phase)
                        beta = 8 * np.sin(2 * np.pi * 21 * t + phase)
                        drift = 14 * np.sin(2 * np.pi * 0.3 * t + phase)
                        blink = (120 if channel < 2 else 20) * np.exp(-(((t % 12 - 3) / 0.18) ** 2))
                        values.append(
                            (alpha + theta + beta + drift + blink + rng.normal(0, 6, rate)).tolist()
                        )
                    writer.append(
                        SampleBatch(
                            session_id=identity,
                            batch_sequence=start // rate,
                            first_sample_index=start,
                            sample_count=rate,
                            timestamps=(started + t).tolist(),
                            eeg=values,
                        )
                    )
                summary = writer.finalize()
                created[-1] = writer.path
                writer = None
                session = AcquisitionSession(
                    id=identity,
                    owner_id=owner.id,
                    patient_id=patient.id,
                    device_id=device.id,
                    request_key=str(uuid4()),
                    state="completed",
                    descriptor=descriptor.model_dump(),
                    snapshot=snapshot,
                    sample_count=seconds * rate,
                    created_at=started,
                    started_at=started,
                    ended_at=started + seconds,
                )
                db.add(session)
                db.flush()
                record = Examination(
                    acquisition_session_id=identity,
                    source_type="synthetic",
                    patient_id=patient.id,
                    device_name=device.name,
                    device_id=device.id,
                    device_snapshot=snapshot["device_snapshot"],
                    eeg_number=eeg_number,
                    recorded_at=started,
                    duration_seconds=seconds,
                    channel_count=channels,
                    sample_rate=rate,
                    filename=f"{identity}.eegrecord.zip",
                    storage_key=identity,
                    size_bytes=summary.size_bytes,
                )
                db.add(record)
            db.commit()
            return len(created)
    except Exception:
        if writer is not None:
            writer.abort("生成演示记录失败")
        for path in created:
            shutil.rmtree(path, ignore_errors=True)
        raise
    finally:
        engine.dispose()


if __name__ == "__main__":
    import argparse

    from eeg_backend.runtime.desktop import acquire_instance_lock
    from eeg_backend.runtime.settings import Settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True)
    args = parser.parse_args()
    settings = Settings()
    lock = acquire_instance_lock(settings.database_path.parent)
    if lock is None:
        parser.exit(1, "测试数据目录正在使用中。\n")
    with lock:
        print(seed_playback_examinations(settings, args.owner))
