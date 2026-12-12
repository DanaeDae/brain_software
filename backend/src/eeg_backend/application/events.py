"""Transactional shared event definitions and immutable annotation snapshots."""

import base64
import hashlib
import json
from time import time

from sqlalchemy import func, select, text, tuple_, update
from sqlalchemy.exc import SQLAlchemyError

from eeg_backend.application.playback import inspect_playback_record
from eeg_backend.domain.events import EventDefinitionRead, EventError, MarkerPage, MarkerRead
from eeg_backend.infrastructure.persistence.database import is_sqlite_unique_violation
from eeg_backend.infrastructure.persistence.models import EventDefinition as E
from eeg_backend.infrastructure.persistence.models import ExaminationEventMarker as M


def conflict():
    raise EventError(409, "数据已更改或存在重复，请刷新后重试")


def list_definitions(db):
    return [
        EventDefinitionRead.model_validate(x)
        for x in db.scalars(
            select(E).where(E.deleted_at.is_(None)).order_by(E.sort_order)
        )
    ]


def save_definitions(db, actor_id, values):
    now = int(time())
    try:
        if values.created:
            db.execute(text("BEGIN IMMEDIATE"))
        # Release active unique keys within this transaction, allowing atomic swaps.
        for item in values.updated + values.deleted:
            result = db.execute(
                update(E)
                .where(
                    E.event_uid == item.event_uid, E.version == item.version, E.deleted_at.is_(None)
                )
                .values(deleted_at=now)
            )
            if result.rowcount != 1:
                conflict()
        db.flush()
        for item in values.deleted:
            db.execute(
                update(E)
                .where(E.event_uid == item.event_uid)
                .values(version=E.version + 1, deleted_by=actor_id)
            )
        for item in values.updated:
            db.execute(
                update(E)
                .where(E.event_uid == item.event_uid)
                .values(
                    name=item.name,
                    code=item.code,
                    color=item.color,
                    version=E.version + 1,
                    deleted_at=None,
                    updated_by=actor_id,
                    updated_at=now,
                )
            )
        if values.created:
            last_order = db.scalar(select(func.max(E.sort_order))) or 0
            for order, item in enumerate(values.created, start=last_order + 1):
                db.add(E(
                    **item.model_dump(), type="custom", created_by=actor_id, created_at=now,
                    sort_order=order,
                ))
        db.commit()
    except (EventError, SQLAlchemyError) as error:
        db.rollback()
        if is_sqlite_unique_violation(error):
            conflict()
        raise
    return list_definitions(db)


def parent(db, settings, patient_id, record_id):
    record, _, scan = inspect_playback_record(db, settings, patient_id, record_id)
    return record.examination_uid, scan.sample_count


def sample_valid(index, count):
    if index >= count:
        raise EventError(422, "采样点超出记录范围")


def list_markers(db, settings, patient_id, record_id, query):
    exam, count = parent(db, settings, patient_id, record_id)
    if not 0 <= query.start_sample <= query.end_sample <= count:
        raise EventError(422, "查询范围超出记录范围")
    stmt = select(M).where(
        M.examination_uid == exam,
        M.deleted_at.is_(None),
        M.sample_index >= query.start_sample,
        M.sample_index < query.end_sample,
    )
    scope = [exam, query.start_sample, query.end_sample]
    if query.cursor:
        try:
            data = json.loads(base64.urlsafe_b64decode(query.cursor.encode()))
            if (
                data[:3] != scope
                or len(data) != 5
                or type(data[3]) is not int
                or not isinstance(data[4], str)
            ):
                raise ValueError()
            stmt = stmt.where(tuple_(M.sample_index, M.marker_uid) > tuple(data[3:]))
        except (ValueError, TypeError, UnicodeError):
            raise EventError(422, "分页位置无效") from None
    rows = list(db.scalars(stmt.order_by(M.sample_index, M.marker_uid).limit(query.limit + 1)))
    cursor = None
    if len(rows) > query.limit:
        rows = rows[: query.limit]
        last = rows[-1]
        cursor = base64.urlsafe_b64encode(
            json.dumps(scope + [last.sample_index, last.marker_uid]).encode()
        ).decode()
    return MarkerPage(items=[MarkerRead.model_validate(x) for x in rows], next_cursor=cursor)


def create_marker(db, settings, actor_id, patient_id, record_id, values):
    exam, count = parent(db, settings, patient_id, record_id)
    digest = hashlib.sha256(
        json.dumps(
            [exam, values.event_uid, values.event_version, values.sample_index],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    old = db.get(M, values.marker_uid)
    if old:
        if old.creation_payload_hash != digest or old.created_by != actor_id:
            conflict()
        return MarkerRead.model_validate(old), False
    sample_valid(values.sample_index, count)
    event = db.get(E, values.event_uid)
    if not event or event.deleted_at is not None or event.version != values.event_version:
        raise EventError(409, "事件定义已更改，请重新选择事件")
    row = M(
        marker_uid=values.marker_uid,
        examination_uid=exam,
        event_uid=event.event_uid,
        sample_index=values.sample_index,
        creation_payload_hash=digest,
        event_name_snapshot=event.name,
        event_code_snapshot=event.code,
        event_color_snapshot=event.color,
        created_by=actor_id,
        created_at=int(time()),
    )
    try:
        # Acquire a write lock and ensure the definition has not changed since read.
        locked = db.execute(
            update(E)
            .where(
                E.event_uid == event.event_uid,
                E.version == values.event_version,
                E.deleted_at.is_(None),
            )
            .values(version=E.version)
        )
        if locked.rowcount != 1:
            conflict()
        db.add(row)
        db.commit()
    except (EventError, SQLAlchemyError) as error:
        db.rollback()
        if not is_sqlite_unique_violation(error):
            raise
        old = db.get(M, values.marker_uid)
        if old and old.creation_payload_hash == digest and old.created_by == actor_id:
            return MarkerRead.model_validate(old), False
        conflict()
    return MarkerRead.model_validate(row), True


def mutate_marker(db, settings, actor_id, patient_id, record_id, marker_uid, values, delete=False):
    exam, count = parent(db, settings, patient_id, record_id)
    row = db.get(M, str(marker_uid))
    if not row or row.examination_uid != exam:
        raise EventError(404, "标记不存在")
    if not delete:
        sample_valid(values.sample_index, count)
    changes = dict(version=M.version + 1)
    if delete:
        changes.update(deleted_by=actor_id, deleted_at=int(time()))
    else:
        changes.update(
            sample_index=values.sample_index, updated_by=actor_id, updated_at=int(time())
        )
    try:
        result = db.execute(
            update(M)
            .where(
                M.marker_uid == str(marker_uid),
                M.examination_uid == exam,
                M.version == values.version,
                M.deleted_at.is_(None),
            )
            .values(**changes)
        )
        if result.rowcount != 1:
            conflict()
        db.commit()
    except (EventError, SQLAlchemyError) as error:
        db.rollback()
        if is_sqlite_unique_violation(error):
            conflict()
        raise
    db.refresh(row)
    return MarkerRead.model_validate(row)


def move_marker(*args):
    return mutate_marker(*args)


def delete_marker(*args):
    mutate_marker(*args, delete=True)
