"""Separate administrator control plane and Bearer-only examination read plane."""

import asyncio
import threading
import time
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from eeg_backend.api.account_management import Admin, lock_and_revalidate
from eeg_backend.api.audit_capture import AuditCapture
from eeg_backend.api.auth import Database
from eeg_backend.application.integration import issue
from eeg_backend.domain.exports import ExportError, ExportRequest
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionSession,
    Examination,
    IntegrationClient,
    IntegrationConfiguration,
    Patient,
)


class IntegrationFileResponse(StreamingResponse):
    def __init__(self, content, *, release, **kwargs):
        self.release = release
        super().__init__(content, **kwargs)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.release()


router = APIRouter(prefix="/api/admin/integration", tags=["integration-management"])


class ClientInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=128)
    expires_at: int | None = Field(default=None, gt=0)


class EnabledInput(BaseModel):
    enabled: bool


class ActiveInput(BaseModel):
    active: bool


def client_view(db, row):
    return {
        key: getattr(row, key)
        for key in (
            "id",
            "name",
            "token_hint",
            "active",
            "created_at",
            "last_used_at",
            "expires_at",
        )
    }


def find_client(db, identity):
    row = db.get(IntegrationClient, identity)
    if not row:
        raise HTTPException(404, "应用不存在")
    return row


def validate_expiry(values):
    if values.expires_at is not None and values.expires_at <= int(time.time()):
        raise HTTPException(422, "到期时间必须晚于当前时间")


@router.get("/config")
def config(request: Request, _admin: Admin):
    return request.app.state.integration.view()


@router.put("/config")
def configure(values: EnabledInput, request: Request, db: Database, admin: Admin):
    service = request.app.state.integration
    with service.lock:
        lock_and_revalidate(db, request, admin)
        row = db.get(IntegrationConfiguration, 1)
        if row is None:
            row = IntegrationConfiguration(id=1)
            db.add(row)
        row.enabled = values.enabled
        db.commit()
        if values.enabled:
            service.start()
        else:
            service.stop()
        return service.view()


def help_document(request):
    from eeg_backend.application.integration_documentation import documentation

    service = request.app.state.integration
    addresses = service.addresses()
    base = addresses[0] if addresses else "https://YOUR_SERVER_HOST:8765/integration/v1"
    return documentation(base)


@router.get("/documentation")
def get_documentation(request: Request, _admin: Admin):
    return help_document(request)


@router.get("/documentation/file")
def download_documentation(request: Request, _admin: Admin, format: str = Query()):
    from eeg_backend.application.integration_documentation import render_docx, render_pdf

    if format not in ("docx", "pdf"):
        raise HTTPException(422, "请选择 Word 或 PDF")
    doc = help_document(request)
    content = render_docx(doc) if format == "docx" else render_pdf(doc)
    media = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if format == "docx"
        else "application/pdf"
    )
    return Response(
        content,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="eeg-integration-v1.{format}"',
        },
    )


@router.get("/clients")
def clients(db: Database, _admin: Admin):
    return [
        client_view(db, row)
        for row in db.scalars(select(IntegrationClient).order_by(IntegrationClient.id.desc()))
    ]


@router.post("/clients", status_code=201)
def create_client(values: ClientInput, request: Request, db: Database, admin: Admin):
    lock_and_revalidate(db, request, admin)
    validate_expiry(values)
    row = IntegrationClient(
        name=values.name,
        expires_at=values.expires_at,
        created_at=int(time.time()),
    )
    token = issue(row)
    db.add(row)
    db.flush()
    db.commit()
    request.state.audit_object = str(row.id)
    return client_view(db, row) | {"token": token}


@router.put("/clients/{identity}")
def update_client(identity: int, values: ClientInput, request: Request, db: Database, admin: Admin):
    lock_and_revalidate(db, request, admin)
    validate_expiry(values)
    row = find_client(db, identity)
    if row.expires_at != values.expires_at:
        row.generation += 1
    row.name, row.expires_at = values.name, values.expires_at
    db.commit()
    request.app.state.integration.cancel_external()
    return client_view(db, row)


@router.put("/clients/{identity}/active")
def active_client(identity: int, values: ActiveInput, request: Request, db: Database, admin: Admin):
    lock_and_revalidate(db, request, admin)
    row = find_client(db, identity)
    if row.active != values.active:
        row.generation += 1
    row.active = values.active
    db.commit()
    request.app.state.integration.cancel_external()
    return client_view(db, row)


@router.post("/clients/{identity}/rotate")
def rotate_client(identity: int, request: Request, db: Database, admin: Admin):
    lock_and_revalidate(db, request, admin)
    row = find_client(db, identity)
    token = issue(row)
    row.generation += 1
    db.commit()
    request.app.state.integration.cancel_external()
    request.state.audit_object = str(row.id)
    return client_view(db, row) | {"token": token}


def create_external_app(service):
    app = FastAPI(title="EEG Integration", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(ExportError)
    async def export_error(_request, error):
        return JSONResponse({"code": error.code, "detail": error.message}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, _error):
        # FastAPI's default validation detail echoes raw input, including credentials.
        return JSONResponse({"code": "invalid_request", "detail": "请求参数无效"}, status_code=422)

    class IntegrationBoundary:
        """Pure ASGI wrapper preserves disconnect messages for long file requests."""

        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http":
                return await self.app(scope, receive, send)
            if not service.allow_request():
                response = JSONResponse(
                    {"code": "rate_limited", "detail": "请求过于频繁，请稍后重试"},
                    status_code=429,
                    headers={"Cache-Control": "no-store", "Retry-After": "1"},
                )
                return await response(scope, receive, send)
            started = False

            async def send_response(message):
                nonlocal started
                if message["type"] == "http.response.start":
                    started = True
                    message["headers"] = list(message.get("headers", [])) + [
                        (b"cache-control", b"no-store"),
                        (b"x-content-type-options", b"nosniff"),
                    ]
                    if scope["path"].startswith("/integration/v1/"):
                        try:
                            await run_in_threadpool(
                                service.record_request,
                                scope.get("state", {}).get("principal"),
                                getattr(scope.get("route"), "name", "unknown"),
                                message["status"],
                            )
                        except Exception:
                            pass
                await send(message)

            try:
                await self.app(scope, receive, send_response)
            except Exception:
                if started:
                    raise
                response = JSONResponse(
                    {"code": "integration_error", "detail": "请求暂时无法完成"},
                    status_code=503,
                )
                await response(scope, receive, send_response)

    app.add_middleware(IntegrationBoundary)
    if service.audit is not None:
        app.add_middleware(AuditCapture, service=service.audit)

    def principal(request: Request):
        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 256:
            raise ExportError("invalid_token", "请提供有效应用凭据", 401)
        value = service.authenticate(token)
        request.state.principal, request.state.token = value, token
        return value

    Auth = Annotated[object, Depends(principal)]

    def examination(db, code):
        result = db.execute(
            select(Examination, AcquisitionSession)
            .join(Patient, Patient.id == Examination.patient_id)
            .join(AcquisitionSession, AcquisitionSession.id == Examination.acquisition_session_id)
            .where(
                Examination.eeg_number == code,
                Examination.deleted_at.is_(None),
                Patient.deleted_at.is_(None),
                AcquisitionSession.state == "completed",
                Examination.source_type != "ab32_test",
            )
        ).first()
        if result is None:
            raise ExportError("examination_not_found", "检查不存在或未完成", 404)
        return result

    def authorize(request, auth, code):
        service.authenticate(request.state.token, principal=auth, heavy=True)
        with Session(service.engine) as db:
            examination(db, code)

    def create_job(request, auth, code, fmt):
        with service.exports.lock:
            authorize(request, auth, code)
            with Session(service.engine) as db:
                record, session = examination(db, code)
                return service.exports.create(
                    session.owner_id,
                    record.patient_id,
                    record.id,
                    ExportRequest(format=fmt, request_key=uuid4()),
                    namespace=auth.namespace,
                )

    @app.get("/integration/v1/files")
    async def download(
        request: Request,
        auth: Auth,
        examination_code: str = Query(min_length=1, max_length=64),
        format: str = Query(),
    ):
        if format not in ("edf", "bdf"):
            raise ExportError("invalid_format", "请选择 EDF 或 BDF", 422)
        if not service.downloads.acquire(blocking=False):
            raise ExportError("download_busy", "文件请求并发已达上限，请稍后重试", 429)
        identity, lease = None, None
        released = False
        release_lock = threading.Lock()

        def release():
            nonlocal released
            with release_lock:
                if not released:
                    released = True
                    try:
                        if lease:
                            lease.release()
                        if identity:
                            owned = service.owned(auth, identity)
                            service.exports.discard(owned.owner, identity, namespace=auth.namespace)
                    except ExportError:
                        pass
                    finally:
                        service.downloads.release()

        def cancel():
            if identity:
                job = service.owned(auth, identity)
                service.exports.cancel(job.owner, identity, namespace=auth.namespace)

        try:
            job = await run_in_threadpool(create_job, request, auth, examination_code, format)
            identity = job.job_id
            request.state.audit_related = identity
            request.state.audit_object = str(job.record_id)
            deadline = time.monotonic() + service.exports.limits.timeout_seconds
            while True:
                if await request.is_disconnected():
                    raise ExportError("download_cancelled", "调用连接已断开", 499)
                await run_in_threadpool(authorize, request, auth, examination_code)
                internal = service.owned(auth, identity)
                job = await run_in_threadpool(
                    service.exports.get, internal.owner, identity, namespace=auth.namespace
                )
                if job.state == "ready":
                    break
                if job.state == "failed":
                    code = job.error.code if job.error else "export_failed"
                    message = job.error.message if job.error else "文件生成失败，请重试"
                    raise ExportError(code, message, 504 if code == "export_timeout" else 409)
                if job.state == "cancelled":
                    raise ExportError("export_cancelled", "文件生成已取消，请重试", 409)
                if time.monotonic() >= deadline:
                    raise ExportError("export_timeout", "文件生成超时，请重试", 504)
                await asyncio.sleep(0.1)
            await run_in_threadpool(authorize, request, auth, examination_code)
            lease = await run_in_threadpool(
                service.exports.acquire_download, internal.owner, identity, namespace=auth.namespace
            )
            size = lease.path.stat().st_size
            if not job.sha256:
                raise ExportError("integrity_failed", "文件缺少校验信息，请重试", 409)

            def stream():
                try:
                    with lease.path.open("rb") as source:
                        while True:
                            try:
                                authorize(request, auth, examination_code)
                            except ExportError:
                                return
                            chunk = source.read(256 * 1024)
                            if not chunk:
                                return
                            yield chunk
                finally:
                    release()

            return IntegrationFileResponse(
                stream(),
                release=release,
                media_type="application/octet-stream",
                headers={
                    "Content-Length": str(size),
                    "X-Checksum-SHA256": job.sha256,
                    "Content-Disposition": f"attachment; filename*=UTF-8''{quote(lease.filename)}",
                },
            )
        except BaseException:
            try:
                await run_in_threadpool(cancel)
            finally:
                release()
            raise

    return app
