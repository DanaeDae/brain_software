"""Workstation diagnostics and authenticated browser timing summaries."""

import asyncio
import heapq
import json
import threading
from datetime import UTC, timedelta
from itertools import islice
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from starlette.background import BackgroundTask

from eeg_backend.api.account_management import Admin
from eeg_backend.api.audit import export_csv, read_rows
from eeg_backend.api.auth import COOKIE_NAME, require_user
from eeg_backend.application.auth import token_digest
from eeg_backend.application.diagnostics import DiagnosticScan, parse_timestamp
from eeg_backend.runtime.diagnostics import event_fields
from eeg_backend.runtime.release import ReleaseInfoError, read_release_info

router = APIRouter(prefix="/api/admin/diagnostics", tags=["diagnostics"])
all_logs_router = APIRouter(prefix="/api/admin/logs", tags=["logs"])
performance_router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"])
exports = threading.BoundedSemaphore(1)
MAX_PERFORMANCE_BODY = 1024

Start = Annotated[str, Query(alias="from", max_length=40)]
End = Annotated[str, Query(alias="to", max_length=40)]


class PerformanceRateLimit:
    """Bound per-session state as well as the total rate of this app instance."""

    def __init__(self):
        self.window = -1
        self.sessions: dict[str, int] = {}
        self.total = 0

    def admit(self, session: str) -> bool:
        window = int(monotonic() // 60)
        if window != self.window:
            self.window = window
            self.sessions.clear()
            self.total = 0
        count = self.sessions.get(session, 0)
        if self.total >= 240 or count >= 60:
            return False
        self.sessions[session] = count + 1
        self.total += 1
        return True


@performance_router.post("/performance", status_code=204, dependencies=[Depends(require_user)])
async def browser_performance(request: Request):
    if request.headers.get("origin") not in request.app.state.settings.allowed_origins:
        raise HTTPException(403, "请求来源不受信任")
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(415, "仅支持 JSON")
    session = token_digest(request.cookies[COOKIE_NAME])
    if not request.app.state.performance_limit.admit(session):
        raise HTTPException(429, "诊断摘要提交过于频繁")
    body = bytearray()
    try:
        async with asyncio.timeout(2):
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_PERFORMANCE_BODY:
                    raise HTTPException(413, "诊断摘要超过大小限制")
                body.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, "诊断摘要接收超时") from None
    try:
        submitted = json.loads(body)
        safe = event_fields(submitted, "browser_performance") if isinstance(submitted, dict) else {}
    except (ValueError, RecursionError):
        raise HTTPException(422, "诊断摘要格式错误") from None
    if not safe or safe != submitted:
        raise HTTPException(422, "诊断摘要格式错误")
    request.app.state.diagnostics.record("browser_performance", **safe)


def scan_range(request, start, end):
    try:
        begin, finish = parse_timestamp(start), parse_timestamp(end)
        if not begin < finish or finish - begin > timedelta(days=15):
            raise ValueError
    except (ValueError, OverflowError):
        raise HTTPException(422, "请选择有效的日志时间范围") from None
    directory = request.app.state.settings.database_path.parent / "logs"
    return DiagnosticScan(directory, begin, finish)


def verify_readable(scan):
    if scan.missing and not scan.has_readable_source:
        raise HTTPException(503, "日志暂时无法读取，请重试")


@router.get("/events")
def events(
    request: Request,
    response: Response,
    _admin: Admin,
    start: Start,
    end: End,
    source: Literal["client", "backend"] | None = None,
    level: Literal["info", "warning", "error"] | None = None,
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    scan = scan_range(request, start, end)
    result = scan.query(source, level, page, page_size)
    verify_readable(scan)
    response.headers["Cache-Control"] = "no-store"
    return result


def audit_range(scan):
    return {
        "from": scan.start.astimezone(UTC).isoformat(),
        "to": scan.end.astimezone(UTC).isoformat(),
    }


def audit_incomplete(request):
    status = request.app.state.audit.status()
    return status.state != "ready" or status.missing_count > 0


@all_logs_router.get("/events")
def all_events(
    request: Request, _admin: Admin, start: Start, end: End,
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    scan = scan_range(request, start, end)
    offset, limit = (page - 1) * page_size, page * page_size
    diagnostics = scan.query(None, None, 1, limit)
    verify_readable(scan)
    # Each source only needs its prefix up to the end of the requested page.
    with read_rows(request, audit_range(scan), 0, limit) as (rows, total, _first):
        fields = ("occurred_at", "actor_type", "actor", "source", "action", "result")
        behavior = (
            {"kind": "behavior", "event": {key: row[key] for key in fields}} for row in rows
        )
        system = ({"kind": "system", "event": row} for row in diagnostics["items"])
        ordered = heapq.merge(
            behavior, system, key=lambda row: parse_timestamp(row["event"]["occurred_at"]),
            reverse=True,
        )
        items = list(islice(ordered, offset, limit))
    return {
        "items": items,
        "total": total + diagnostics["total"],
        "missing_sources": diagnostics["missing_sources"],
        "audit_incomplete": audit_incomplete(request),
    }


def bundle_response(request, scan, *, include_audit=False):
    if not exports.acquire(blocking=False):
        raise HTTPException(429, "正在生成诊断包，请稍后重试")
    try:
        try:
            version = read_release_info().product_version
        except ReleaseInfoError:
            version = None
        audit_csv = export_csv(request, audit_range(scan)) if include_audit else None
        incomplete = include_audit and audit_incomplete(request)
        content = scan.bundle(version, audit_csv=audit_csv, audit_incomplete=incomplete)
        verify_readable(scan)
        filename = "eeg-all-logs.zip" if include_audit else "eeg-diagnostics.zip"
        headers = {
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-EEG-Diagnostics-Missing-Sources": ",".join(sorted(scan.missing)),
        }
        if incomplete:
            headers["X-EEG-Audit-Incomplete"] = "1"
        if include_audit and len(content) > 70 * 1024**2:
            raise HTTPException(422, "日志包过大，请缩小时间范围")
        return Response(
            content,
            media_type="application/zip",
            background=BackgroundTask(exports.release),
            headers=headers,
        )
    except BaseException:
        exports.release()
        raise


@router.get("/bundle")
def bundle(request: Request, _admin: Admin, start: Start, end: End):
    return bundle_response(request, scan_range(request, start, end))


@all_logs_router.get("/bundle")
def all_bundle(request: Request, _admin: Admin, start: Start, end: End):
    return bundle_response(request, scan_range(request, start, end), include_audit=True)
