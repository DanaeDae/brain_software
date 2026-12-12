import time

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from eeg_backend.domain.examination_configuration import (
    DeviceInfo,
    DeviceInput,
    DeviceSnapshot,
    ExaminationIndexInput,
    FrozenExaminationConfiguration,
    RecordConfiguration,
)
from eeg_backend.domain.patients import PatientError
from eeg_backend.infrastructure.persistence.database import is_sqlite_unique_violation
from eeg_backend.infrastructure.persistence.models import Device, Examination, Patient


def list_devices(db: Session, include_disabled: bool = False) -> list[DeviceInfo]:
    query = select(Device).order_by(Device.id)
    if not include_disabled:
        query = query.where(Device.disabled_at.is_(None))
    return [DeviceInfo.model_validate(row) for row in db.scalars(query)]


def save_device(db: Session, values: DeviceInput, device_id: int | None = None) -> DeviceInfo:
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        row = (
            db.get(Device, device_id, populate_existing=True) if device_id is not None else Device()
        )
        if row is None:
            raise PatientError(404, "设备不存在")
        if row.ab32_udn and (
            values.device_type.casefold() != "ab-32"
            or (
                "serial_number" in values.model_fields_set
                and (values.serial_number or "").upper() != (row.serial_number or "").upper()
            )
        ):
            raise PatientError(409, "已验证的采集盒型号和序列号不能修改")
        now = int(time.time())
        if device_id is None:
            row.created_at = now
            db.add(row)
        for key, value in values.model_dump(exclude={"disabled"}).items():
            if key == "connection_port" and key not in values.model_fields_set:
                continue
            if key == "serial_number" and row.ab32_udn and key not in values.model_fields_set:
                continue
            setattr(row, key, value)
        row.disabled_at = (row.disabled_at or now) if values.disabled else None
        row.updated_at = now
        db.flush()
        result = DeviceInfo.model_validate(row)
        db.commit()
        return result
    except IntegrityError as error:
        db.rollback()
        if is_sqlite_unique_violation(error):
            raise PatientError(409, "设备序列号已存在") from None
        raise
    except Exception:
        db.rollback()
        raise


def freeze_configuration(
    db: Session,
    patient_id: str,
    device_id: int,
    actual_channel_count: int,
    actual_sample_rate: int,
    *,
    commit: bool = True,
) -> FrozenExaminationConfiguration:
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        patient = db.get(Patient, patient_id, populate_existing=True)
        device = db.get(Device, device_id, populate_existing=True)
        if patient is None or patient.deleted_at is not None:
            raise PatientError(404, "患者不存在")
        if device is None:
            raise PatientError(404, "设备不存在")
        if device.disabled_at is not None:
            raise PatientError(409, "设备已停用")
        frozen = FrozenExaminationConfiguration(
            patient_id=patient_id,
            device_id=device.id,
            device_snapshot=DeviceSnapshot(
                **{
                    key: getattr(device, key)
                    for key in (
                        "name",
                        "device_type",
                        "serial_number",
                        "ip_address",
                        "channel_count",
                        "default_sample_rate",
                    )
                },
                actual_channel_count=actual_channel_count,
                actual_sample_rate=actual_sample_rate,
            ),
        )
        if commit:
            db.commit()
        return frozen
    except Exception:
        db.rollback()
        raise


def create_configured_examination(
    db: Session, frozen: FrozenExaminationConfiguration, values: ExaminationIndexInput
) -> Examination:
    if not isinstance(frozen, FrozenExaminationConfiguration):
        raise PatientError(422, "新检查必须提供已冻结的设备信息")
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        patient = db.get(Patient, frozen.patient_id, populate_existing=True)
        if patient is None or patient.deleted_at is not None:
            raise PatientError(404, "患者不存在")
        if db.get(Device, frozen.device_id, populate_existing=True) is None:
            raise PatientError(404, "设备不存在")
        row = Examination(
            **values.model_dump(),
            patient_id=frozen.patient_id,
            device_id=frozen.device_id,
            device_snapshot=frozen.device_snapshot.model_dump(),
            device_name=frozen.device_snapshot.name,
            channel_count=frozen.device_snapshot.actual_channel_count,
            sample_rate=frozen.device_snapshot.actual_sample_rate,
        )
        db.add(row)
        db.flush()
        db.commit()
        db.refresh(row)
        return row
    except IntegrityError:
        db.rollback()
        raise PatientError(409, "脑电图号已存在或检查配置无效") from None
    except Exception:
        db.rollback()
        raise


def get_record_configuration(db: Session, patient_id: str, record_id: int) -> RecordConfiguration:
    row = db.scalar(
        select(Examination)
        .join(Patient)
        .where(
            Patient.id == patient_id,
            Patient.deleted_at.is_(None),
            Examination.id == record_id,
            Examination.patient_id == patient_id,
            Examination.deleted_at.is_(None),
        )
    )
    if row is None:
        raise PatientError(404, "检查记录不存在")
    return RecordConfiguration(
        device_id=row.device_id,
        device_snapshot=row.device_snapshot,
        legacy_device_name=row.device_name,
        channel_count=row.channel_count,
        sample_rate=row.sample_rate,
    )
