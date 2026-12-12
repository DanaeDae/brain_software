"""Prepare an isolated development record from public MNE EEG, via EDF.

This is a developer fixture, not a general clinical EDF importer. The legacy
internal source tag is required by the current recording format; provenance
explicitly identifies real public sample data, never synthetic EEG or AB-32.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
from uuid import uuid4

import mne
import numpy as np
from eeg_backend.acquisition.recording import RecordingWriter
from eeg_backend.application.auth import create_user
from eeg_backend.application.patients import create_patient
from eeg_backend.domain.acquisition import DeviceDescriptor, SampleBatch
from eeg_backend.domain.patients import PatientInput
from eeg_backend.domain.settings import MONTAGE_ELECTRODES
from eeg_backend.infrastructure.persistence.database import (
    build_engine,
    initialize_database,
)
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Device,
    Examination,
    User,
)
from eeg_backend.runtime.desktop import acquire_instance_lock
from eeg_backend.runtime.settings import Settings
from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
USERNAME = "psd_demo"
PASSWORD = "PsdDemo2026"
RECORD_NUMBER = "MNE-PSD-EEG32-500HZ"


def read_sample_edf(edf: Path):
    """Read our EDF fixture, verifying its sidecar and excluding final EDF padding."""
    provenance = json.loads(edf.with_suffix(".provenance.json").read_text(encoding="utf-8"))
    with edf.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
    if provenance.get("edf_sha256") != checksum:
        raise ValueError("EDF 与来源信息的校验值不一致")
    with mne.io.read_raw_edf(edf, preload=True, verbose=False) as raw:
        count = provenance["samples"]
        names = raw.ch_names
        if (type(count) is not int or not 0 < count <= raw.n_times
                or raw.info["sfreq"] != 500 or len(names) != 32
                or names != provenance["channels"]):
            raise ValueError("EDF 通道、采样率或有效样本数与来源信息不一致")
        if (provenance.get("montage_kind") == "project_32_demo"
                and names != MONTAGE_ELECTRODES):
            raise ValueError("EDF 通道名称与项目预设电极顺序不一致")
        values = raw.get_data(stop=count) * 1e6
        measured_at = raw.info["meas_date"]
        reference = mne.io.RawArray(values * 1e-6, raw.info.copy(), verbose=False)
    return values, names, count, measured_at, reference, provenance


def prepare(input_path: Path, data_dir: Path, *, project_electrodes=False, edf_output=None):
    # Keep fixtures and their known development credentials out of production data.
    data_dir = data_dir.resolve()
    data_dir.relative_to((ROOT / ".runtime").resolve())
    settings = Settings(data_dir=data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    lock = acquire_instance_lock(data_dir)
    if lock is None:
        raise ValueError("请先停止使用该演示数据目录的服务")
    with lock:
        initialize_database(settings)
        engine = build_engine(settings)
        try:
            with Session(engine) as db:
                if db.scalar(select(Examination.id).where(Examination.eeg_number == RECORD_NUMBER)):
                    raise ValueError("演示记录已存在，不会覆盖")
                user_exists = db.scalar(select(User.id).where(User.username == USERNAME))
            if user_exists is None:
                create_user(settings, USERNAME, PASSWORD)
            artifacts = data_dir / "sample-conversion" / uuid4().hex[:8]
            artifacts.mkdir(parents=True)
            if input_path.suffix.lower() == ".edf":
                if project_electrodes or edf_output is not None:
                    raise ValueError("已有 EDF 直接按通道字段读取，不再重命名或重新导出")
                edf = input_path.resolve()
                values, names, count, measured_at, reference, provenance = read_sample_edf(edf)
                reference.save(artifacts / "reference-import_raw.fif", fmt="double", verbose=False)
            else:
                edf = (edf_output.resolve() if edf_output is not None
                       else artifacts / "sample-eeg32-500hz.edf")
                if edf.exists() or edf.with_suffix(".provenance.json").exists():
                    raise ValueError("样例 EDF 或来源信息已存在，不会覆盖")
                edf.parent.mkdir(parents=True, exist_ok=True)
                with input_path.open("rb") as source:
                    source_hash = hashlib.file_digest(source, "sha256").hexdigest()
                with mne.io.read_raw_fif(input_path, preload=False, verbose=False) as raw:
                    montage = raw.get_montage().get_positions()
                    eeg_montage = {
                        "coordinate_frame": montage["coord_frame"],
                        "positions_m": {name: point.tolist()
                                        for name, point in montage["ch_pos"].items()},
                    }
                    picks = mne.pick_types(raw.info, eeg=True, exclude=[])[:32]
                    original_rate = raw.info["sfreq"]
                    original_samples = int(raw.n_times)
                    original_first_sample = int(raw.first_samp)
                    raw.pick(picks).load_data().resample(500, verbose=False)
                    original_names = raw.ch_names.copy()
                    channel_mapping = dict(zip(original_names, original_names, strict=True))
                    if project_electrodes:
                        # Explicit demonstration wiring, NOT an anatomical correspondence.
                        channel_mapping = dict(zip(original_names, MONTAGE_ELECTRODES, strict=True))
                        raw.rename_channels(channel_mapping)
                        raw.set_montage(None)
                    count = int(raw.n_times)
                    measured_at = raw.info["meas_date"]
                    raw.export(edf, fmt="edf", overwrite=False, verbose=False)
                with mne.io.read_raw_edf(edf, preload=True, verbose=False) as imported:
                    # EDF pads its final data record; never turn that padding into EEG.
                    values = imported.get_data(stop=count) * 1e6
                    names = imported.ch_names
                    # The input sample has no acquisition annotations. Build the
                    # comparison FIF without EDF's generated end-padding annotation.
                    reference = mne.io.RawArray(values * 1e-6, imported.info.copy(), verbose=False)
                    reference.save(artifacts / "reference-import_raw.fif", fmt="double", verbose=False)
                provenance = {
                    "dataset": "MNE public sample_audvis_raw", "input_sha256": source_hash,
                    "original_rate_hz": original_rate, "original_samples": original_samples,
                    "original_first_sample": original_first_sample,
                    "channels": names, "selection": "first 32 EEG channels, exclude=[]",
                    "resampled_rate_hz": 500, "samples": count,
                    "conversion": "FIF -> 500 Hz EEG subset -> EDF -> internal record",
                    "internal_container_source": "synthetic (legacy fixture container only)",
                    "signal_origin": "public measured EEG; not generated or AB-32",
                    "channel_mapping": channel_mapping,
                    "montage_kind": "project_32_demo" if project_electrodes else "measured",
                    "mapping_note": (
                        "Demonstration only: original EEG channels assigned in order to project "
                        "electrode labels, not anatomical equivalence or measured 10-10 positions."
                        if project_electrodes else "Original channel names and measured coordinates."
                    ),
                    ("original_eeg_montage" if project_electrodes else "eeg_montage"): eeg_montage,
                }
                with edf.open("rb") as exported:
                    provenance["edf_sha256"] = hashlib.file_digest(exported, "sha256").hexdigest()
                edf.with_suffix(".provenance.json").write_text(
                    json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8",
                )
            (artifacts / "provenance.json").write_text(
                json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8",
            )
            with Session(engine) as db:
                owner = db.scalar(select(User).where(User.username == USERNAME))
                patient = create_patient(db, PatientInput(
                    name="MNE公开样本（PSD验证）", birth_date="1970-01-01", sex="unknown",
                ))
                started = int(measured_at.timestamp()) if measured_at else 946684800
                device = Device(
                    name="MNE sample（前32通道，EDF转换）", device_type="public_eeg_fixture",
                    channel_count=32, default_sample_rate=500,
                    created_at=started, updated_at=started,
                )
                db.add(device)
                db.flush()
                identity = str(uuid4())
                descriptor = DeviceDescriptor(
                    source_type="synthetic", device_identity=provenance,
                    channels=[{"id": f"MNE{i}", "name": name, "unit": "µV"}
                              for i, name in enumerate(names)],
                    sample_rate_hz=500, timestamp_source="device",
                )
                snapshot = {
                    "patient_id": patient.id, "device_id": device.id,
                    "device_snapshot": {"name": device.name},
                    "sample_rate": 500, "channel_count": 32, "gain": 1,
                    "public_sample_provenance": provenance,
                }
                writer = RecordingWriter(data_dir / "records", identity, descriptor, snapshot)
                try:
                    for start in range(0, count, 500):
                        stop = min(count, start + 500)
                        writer.append(SampleBatch(
                            session_id=identity, batch_sequence=start // 500,
                            first_sample_index=start, sample_count=stop - start,
                            timestamps=(started + np.arange(start, stop) / 500).tolist(),
                            eeg=values[:, start:stop].tolist(),
                        ))
                    summary = writer.finalize()
                except Exception:
                    writer.abort("演示数据转换失败")
                    raise
                db.add(AcquisitionSession(
                    id=identity, owner_id=owner.id, patient_id=patient.id, device_id=device.id,
                    request_key=str(uuid4()), state="completed", descriptor=descriptor.model_dump(),
                    snapshot=snapshot, sample_count=count, created_at=started, started_at=started,
                    ended_at=started + math.ceil(count / 500),
                ))
                db.flush()
                db.add(Examination(
                    acquisition_session_id=identity, source_type="synthetic", patient_id=patient.id,
                    device_id=device.id, device_name=device.name,
                    device_snapshot=snapshot["device_snapshot"], eeg_number=RECORD_NUMBER,
                    recorded_at=started, duration_seconds=math.ceil(count / 500),
                    channel_count=32, sample_rate=500, filename=f"{identity}.eegrecord.zip",
                    storage_key=identity, size_bytes=summary.size_bytes,
                ))
                db.commit()
            print(json.dumps({"record": RECORD_NUMBER, "edf": str(edf),
                              "username": USERNAME, "data_dir": str(data_dir)}, ensure_ascii=False))
        finally:
            engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--project-electrodes", action="store_true",
                        help="按通道顺序映射到项目标准电极名，仅用于演示")
    parser.add_argument("--edf-output", type=Path, help="额外指定 EDF 保存位置（不覆盖已有文件）")
    args = parser.parse_args()
    prepare(args.input, args.data_dir, project_electrodes=args.project_electrodes,
            edf_output=args.edf_output)
