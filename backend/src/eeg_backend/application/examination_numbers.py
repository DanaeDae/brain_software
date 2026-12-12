"""Reserve workstation-wide daily examination numbers in the caller's write transaction."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from eeg_backend.domain.acquisition import AcquisitionError
from eeg_backend.domain.patients import BEIJING
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Examination,
    IdentityConfiguration,
    IdentitySequence,
)


def allocate_examination_number(db: Session, started_at: int) -> str:
    """Caller holds BEGIN IMMEDIATE and commits the number with its acquisition session."""
    configuration = db.get(IdentityConfiguration, 1)
    if configuration is None:
        raise AcquisitionError("numbering_unavailable", "无法分配检查号，请重新启动服务后重试", 503)
    day = datetime.fromtimestamp(started_at, BEIJING).strftime("%Y%m%d")
    key = (configuration.node_uid, day, "E")
    current = db.get(IdentitySequence, key)
    last = current.next_value if current else 0
    # Include deleted records and failed sessions. Older/imported numbers must
    # remain reserved even if they predate this sequence or its last backup.
    pattern = f"EX-{day}-[0-9][0-9][0-9][0-9]"
    for column in (AcquisitionSession.examination_code, Examination.eeg_number):
        existing = db.scalar(select(func.max(column)).where(column.op("GLOB")(pattern)))
        if existing:
            last = max(last, int(existing[-4:]))
    if last >= 9999:
        raise AcquisitionError(
            "examination_numbers_exhausted", "当天检查号已用尽，无法开始采集", 409,
        )
    number = last + 1
    if current:
        current.next_value = number
    else:
        db.add(IdentitySequence(
            node_uid=configuration.node_uid, day=day, kind="E", next_value=number,
        ))
    return f"EX-{day}-{number:04d}"
