"""Read and export safety audit events for authenticated administrators."""

import csv
import io
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response

from eeg_backend.api.account_management import Admin
from eeg_backend.infrastructure.persistence.audit_store import AuditIntegrityError

router = APIRouter(prefix="/api/admin/audit", tags=["audit"])
MAX_EXPORT = 20000
FILTER = Annotated[str | None, Query(max_length=64)]


def filters(from_, to, actor, source, action, object_id, result):
    def normalized(value):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise HTTPException(422, "请选择带时区的时间范围")
        return value.astimezone(UTC).isoformat()

    start, end = normalized(from_), normalized(to)
    if start is not None and end is not None and start >= end:
        raise HTTPException(422, "结束时间必须晚于开始时间")
    return {"from": start, "to": end, "actor": actor, "source": source,
            "action": action, "object_id": object_id, "result": result}


@contextmanager
def read_rows(request, selected, offset, limit, *, verify=False):
    audit = request.app.state.audit
    store = audit.store
    if store is None:
        raise HTTPException(503, "审计记录暂不可用")
    try:
        with store.query_rows(selected, offset=offset, limit=limit, verify=verify) as result:
            yield result
    except AuditIntegrityError:
        audit.invalidate()
        raise HTTPException(503, "审计记录完整性校验失败") from None
    except (OSError, sqlite3.Error, ValueError, TypeError):
        raise HTTPException(503, "审计记录暂不可用或完整性校验失败") from None


@router.get("/events")
def events(
    request: Request, _admin: Admin, from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None, actor: FILTER = None, source: FILTER = None,
    action: FILTER = None, object_id: FILTER = None, result: FILTER = None,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    selected = filters(from_, to, actor, source, action, object_id, result)
    with read_rows(request, selected, (page - 1) * page_size, page_size) as (rows, total, first):
        items = list(rows)
    return {"items": items, "total": total, "coverage_from": first,
            "status": asdict(request.app.state.audit.status())}


def csv_value(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n"))
        or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
    ):
        return "'" + value
    return value


def export_csv(request, selected):
    fields = ("seq", "occurred_at", "actor_type", "actor", "source", "action",
              "object_type", "object_id", "result", "reason", "operation_id")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(fields)
    with read_rows(request, selected, 0, MAX_EXPORT, verify=True) as (rows, total, _first):
        if total > MAX_EXPORT:
            raise HTTPException(422, "导出记录超过 20000 条，请缩小筛选范围")
        for row in rows:
            writer.writerow(csv_value(row[field]) for field in fields)
    return "\ufeff" + buffer.getvalue()


@router.get("/export")
def export(
    request: Request, _admin: Admin, from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None, actor: FILTER = None, source: FILTER = None,
    action: FILTER = None, object_id: FILTER = None, result: FILTER = None,
):
    selected = filters(from_, to, actor, source, action, object_id, result)
    return Response(
        export_csv(request, selected), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="eeg-audit.csv"'},
    )


@router.post("/verify")
def verify(request: Request, _admin: Admin):
    result = request.app.state.audit.verify()
    if result is None:
        raise HTTPException(503, "审计记录暂不可用")
    if not result.healthy:
        request.state.audit_reason = "integrity_failed"
    return asdict(result)
