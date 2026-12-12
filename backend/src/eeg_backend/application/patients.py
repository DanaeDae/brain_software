import hashlib
import json
import time
from datetime import date, datetime
from datetime import time as day_time
from pathlib import Path

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from eeg_backend.domain.acquisition import INTERNAL_RECORD_SOURCES
from eeg_backend.domain.patients import (
    BEIJING,
    PatientDetail,
    PatientError,
    PatientFilters,
    PatientInput,
    PatientPage,
    PatientSummary,
    RecordDetail,
    RecordFilters,
    RecordPage,
    RecordSummary,
)
from eeg_backend.infrastructure.persistence.database import is_sqlite_unique_violation
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Examination,
    Patient,
    PatientCreateRequest,
    PatientNameTerm,
    PatientSequence,
)
from eeg_backend.infrastructure.security.patient_data import session_cipher
from eeg_backend.runtime.settings import Settings


def name_contains(db: Session, value: str):
    token = session_cipher(db).search_token(value)
    return Patient.id.in_(select(PatientNameTerm.patient_id).where(PatientNameTerm.token == token))


def _matching_display_name_ids(db: Session, value: str) -> list[str]:
    digit_start = len(value.rstrip("0123456789"))
    # A real name may itself end in digits, so check each possible suffix split.
    names = [
        value[:split]
        for split in range(max(1, digit_start), len(value))
        if value[split] != "0"
    ]
    if not names:
        return []

    # Keep the candidate lookup, count, and page consistent with a single SQLite
    # snapshot if another request renumbers the same-name group.
    connection = db.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")

    cipher = session_cipher(db)
    candidates = db.scalars(
        select(Patient).where(
            Patient.deleted_at.is_(None),
            Patient.name_index.in_([cipher.name_digest(name) for name in names]),
        )
    )
    return [patient.id for patient in candidates if patient.display_name == value]


def latest_assessment():
    return (
        select(func.max(Examination.recorded_at))
        .where(
            Examination.patient_id == Patient.id,
            Examination.deleted_at.is_(None),
        )
        .correlate(Patient)
        .scalar_subquery()
    )


def day_start(value: date) -> int:
    return int(datetime.combine(value, day_time.min, tzinfo=BEIJING).timestamp())


def list_patients(db: Session, filters: PatientFilters) -> PatientPage:
    latest = latest_assessment()
    conditions = [Patient.deleted_at.is_(None)]
    if filters.keyword:
        display_name_ids = _matching_display_name_ids(db, filters.keyword)
        keyword_matches = [
            Patient.id.contains(filters.keyword, autoescape=True),
            Patient.patient_code.contains(filters.keyword, autoescape=True),
            name_contains(db, filters.keyword),
        ]
        if display_name_ids:
            keyword_matches.append(Patient.id.in_(display_name_ids))
        conditions.append(or_(*keyword_matches))
    if filters.patient_id:
        conditions.append(
            or_(
                Patient.id.contains(filters.patient_id, autoescape=True),
                Patient.patient_code.contains(filters.patient_id, autoescape=True),
            )
        )
    if filters.name:
        conditions.append(name_contains(db, filters.name))
    for expression, start, end in [
        (Patient.created_at, filters.created_from, filters.created_to),
        (latest, filters.assessment_from, filters.assessment_to),
    ]:
        if start:
            conditions.append(expression >= day_start(start))
        if end:
            conditions.append(expression < day_start(end) + 86400)
    total = db.scalar(select(func.count()).select_from(Patient).where(*conditions)) or 0
    rows = db.execute(
        select(Patient, latest)
        .where(*conditions)
        .order_by(Patient.created_at.desc(), Patient.id.desc())
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    )
    return PatientPage(
        items=[
            PatientSummary.model_validate(patient).model_copy(update={"last_assessment_at": recent})
            for patient, recent in rows
        ],
        total=total,
        page=filters.page,
        page_size=filters.page_size,
    )


def patient_detail(db: Session, patient_id: str) -> PatientDetail:
    result = db.execute(
        select(Patient, latest_assessment()).where(
            Patient.id == patient_id,
            Patient.deleted_at.is_(None),
        )
    ).first()
    if result is None:
        raise PatientError(404, "患者不存在或已删除")
    patient, latest = result
    return PatientDetail.model_validate(patient).model_copy(update={"last_assessment_at": latest})


def refresh_display_names(db: Session, names: set[str]) -> None:
    """Caller holds the SQLite write lock; only active names participate."""
    db.flush()
    for name in names:
        group = list(
            db.scalars(
                select(Patient)
                .where(
                    Patient.name_index == session_cipher(db).name_digest(name),
                    Patient.deleted_at.is_(None),
                )
                .order_by(Patient.created_at, Patient.id)
            )
        )
        for index, patient in enumerate(group, 1):
            patient.display_name = f"{name}{index}" if len(group) > 1 else name


def next_patient_id(db: Session) -> dict[str, str]:
    day = datetime.now(BEIJING).strftime("%Y%m%d")
    current = db.get(PatientSequence, day)
    number = current.next_value + 1 if current else 1
    if number > 9999:
        raise PatientError(409, "当天建档编号已用尽，请联系管理员")
    return {"id": f"{day}{number:04d}"}


def update_patient(db: Session, patient_id: str, values: PatientInput) -> PatientDetail:
    db.execute(text("BEGIN IMMEDIATE"))
    patient = db.scalar(
        select(Patient).where(Patient.id == patient_id, Patient.deleted_at.is_(None))
    )
    if patient is None:
        db.rollback()
        raise PatientError(404, "患者不存在或已删除")
    old_name = patient.name
    for key, value in values.model_dump().items():
        setattr(patient, key, value)
    patient.version += 1
    refresh_display_names(db, {old_name, patient.name})
    db.commit()
    return patient_detail(db, patient_id)


def create_patient(
    db: Session,
    values: PatientInput,
    *,
    confirm_duplicate: bool = False,
    request_key: str | None = None,
) -> PatientDetail:
    now = int(time.time())
    day = datetime.fromtimestamp(now, BEIJING).strftime("%Y%m%d")
    payload_hash = hashlib.sha256(
        json.dumps(
            values.model_dump(mode="json"),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        if request_key:
            existing = db.get(PatientCreateRequest, request_key)
            if existing:
                if existing.payload_hash != payload_hash:
                    db.rollback()
                    raise PatientError(409, "请求标识已用于其他患者信息")
                patient_id = existing.patient_id
                db.commit()
                return patient_detail(db, patient_id)
        duplicate = db.scalar(
            select(Patient.id)
            .where(
                Patient.name_index == session_cipher(db).name_digest(values.name),
                Patient.deleted_at.is_(None),
            )
            .limit(1)
        )
        if duplicate and not confirm_duplicate:
            db.rollback()
            raise PatientError(409, "存在同名患者，请核对后确认是否继续建档")
        number = db.scalar(
            insert(PatientSequence)
            .values(day=day, next_value=1)
            .on_conflict_do_update(
                index_elements=[PatientSequence.day],
                set_={"next_value": PatientSequence.next_value + 1},
            )
            .returning(PatientSequence.next_value)
        )
        if number is None or number > 9999:
            db.rollback()
            raise PatientError(409, "当天建档编号已用尽，请联系管理员")
        patient = Patient(id=f"{day}{number:04d}", created_at=now, **values.model_dump())
        db.add(patient)
        db.flush()
        refresh_display_names(db, {patient.name})
        if request_key:
            db.add(
                PatientCreateRequest(
                    request_key=request_key, payload_hash=payload_hash, patient_id=patient.id
                )
            )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if is_sqlite_unique_violation(error):
            raise PatientError(409, "建档冲突，请刷新后检查患者档案") from None
        raise
    return patient_detail(db, patient.id)


def delete_patients(db: Session, ids: list[str]) -> tuple[str, ...]:
    from eeg_backend.domain.acquisition import ACTIVE_STATES
    from eeg_backend.infrastructure.persistence.models import AcquisitionSession

    db.execute(text("BEGIN IMMEDIATE"))
    active = db.scalar(
        select(AcquisitionSession.id).where(
            AcquisitionSession.patient_id.in_(ids), AcquisitionSession.state.in_(ACTIVE_STATES)
        )
    )
    if active:
        db.rollback()
        raise PatientError(409, "患者存在活动采集，请先停止或取消")
    matching = list(db.scalars(
        select(Patient).where(Patient.id.in_(ids), Patient.deleted_at.is_(None))
    ))
    affected = tuple(patient.id for patient in matching)
    names = {patient.name for patient in matching}
    db.execute(
        update(Patient)
        .where(Patient.id.in_(affected))
        .values(deleted_at=int(time.time()))
    )
    refresh_display_names(db, names)
    db.commit()
    return affected


def record_path(record: Examination, settings: Settings) -> Path | None:
    root = (settings.data_dir.expanduser().resolve() / "records").resolve()
    key = Path(record.storage_key)
    if key.is_absolute():
        return None
    candidate = (root / key).resolve()
    if not candidate.is_relative_to(root):
        return None
    if record.source_type in INTERNAL_RECORD_SOURCES:
        if not candidate.is_dir() or candidate.is_symlink():
            return None
        return candidate
    if not candidate.is_file():
        return None
    return candidate


def list_records(db: Session, patient_id: str, settings: Settings) -> list[RecordSummary]:
    patient = patient_detail(db, patient_id)
    rows = db.scalars(
        select(Examination)
        .where(
            Examination.patient_id == patient_id,
            Examination.deleted_at.is_(None),
        )
        .order_by(Examination.recorded_at.desc(), Examination.id.desc())
    )
    return [
        RecordSummary.model_validate(row).model_copy(
            update={
                "available": record_path(row, settings) is not None,
                "patient_id": patient_id,
                "patient_uid": patient.patient_uid,
                "patient_code": patient.patient_code,
            }
        )
        for row in rows
    ]


def list_all_records(db: Session, filters: RecordFilters, settings: Settings) -> RecordPage:
    conditions = [Examination.deleted_at.is_(None), Patient.deleted_at.is_(None)]
    if filters.keyword:
        conditions.append(
            or_(
                Examination.eeg_number.contains(filters.keyword, autoescape=True),
                Patient.id.contains(filters.keyword, autoescape=True),
                Patient.patient_code.contains(filters.keyword, autoescape=True),
                name_contains(db, filters.keyword),
            )
        )
    if filters.patient_id:
        conditions.append(
            or_(
                Patient.id.contains(filters.patient_id, autoescape=True),
                Patient.patient_code.contains(filters.patient_id, autoescape=True),
            )
        )
    if filters.patient_name:
        conditions.append(name_contains(db, filters.patient_name))
    if filters.eeg_number:
        conditions.append(Examination.eeg_number.contains(filters.eeg_number, autoescape=True))
    if filters.device_name:
        conditions.append(Examination.device_name.contains(filters.device_name, autoescape=True))
    if filters.recorded_from:
        conditions.append(Examination.recorded_at >= day_start(filters.recorded_from))
    if filters.recorded_to:
        end = day_start(filters.recorded_to) + 86400
        # Positive durations make this start bound redundant but let SQLite seek by time.
        conditions.extend((Examination.recorded_at < end, Examination.ended_at < end))
    total = (
        db.scalar(select(func.count()).select_from(Examination).join(Patient).where(*conditions))
        or 0
    )
    rows = db.execute(
        select(Examination, Patient)
        .join(Patient)
        .where(*conditions)
        .order_by(Examination.recorded_at.desc(), Examination.id.desc())
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
    )
    items = [
        RecordSummary.model_validate(record).model_copy(
            update={
                "available": record_path(record, settings) is not None,
                "patient_id": record.patient_id,
                "patient_name": patient.display_name or patient.name,
                "patient_uid": patient.patient_uid,
                "patient_code": patient.patient_code,
            }
        )
        for record, patient in rows
    ]
    return RecordPage(items=items, total=total, page=filters.page, page_size=filters.page_size)


def get_record(db: Session, patient_id: str, record_id: int) -> Examination:
    patient_detail(db, patient_id)
    record = db.scalar(
        select(Examination).where(
            Examination.id == record_id,
            Examination.patient_id == patient_id,
            Examination.deleted_at.is_(None),
        )
    )
    if record is None:
        raise PatientError(404, "检查记录不存在或已删除")
    return record


def delete_record(db: Session, patient_id: str, record_id: int) -> None:
    record = get_record(db, patient_id, record_id)
    record.deleted_at = int(time.time())
    db.commit()


def record_detail(
    db: Session, patient_id: str, record_id: int, settings: Settings, owner_id: int
) -> RecordDetail:
    record = get_record(db, patient_id, record_id)
    patient = patient_detail(db, patient_id)
    if record.acquisition_session_id:
        session = db.get(AcquisitionSession, record.acquisition_session_id)
        if session is None:
            raise PatientError(409, "采集记录不存在")
    root = (settings.data_dir.expanduser().resolve() / "records").resolve()
    key = Path(record.storage_key)
    address = None
    try:
        candidate = root / key
        if (
            record.storage_key
            and not key.is_absolute()
            and ".." not in key.parts
            and not candidate.is_symlink()
            and candidate.resolve().is_relative_to(root)
        ):
            address = str(candidate.resolve())
    except (OSError, ValueError, RuntimeError):
        pass
    return RecordDetail.model_validate(record).model_copy(
        update={
            "patient_name": patient.name,
            "patient_uid": patient.patient_uid,
            "patient_code": patient.patient_code,
            "patient_id": patient_id,
            "available": address is not None and record_path(record, settings) is not None,
            "file_path": address,
            "device_name": (record.device_snapshot or {}).get("serial_number")
            or (record.device_snapshot or {}).get("name")
            or record.device_name,
        }
    )
