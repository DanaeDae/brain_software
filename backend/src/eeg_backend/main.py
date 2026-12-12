import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError

from eeg_backend.api.account_management import router as account_management_router
from eeg_backend.api.acquisition import router as acquisition_router
from eeg_backend.api.admin_messages import router as admin_messages_router
from eeg_backend.api.audit import router as audit_router
from eeg_backend.api.audit_capture import AuditCapture
from eeg_backend.api.auth import router
from eeg_backend.api.database_errors import database_error_response
from eeg_backend.api.diagnostics import PerformanceRateLimit, all_logs_router, performance_router
from eeg_backend.api.diagnostics import router as diagnostics_router
from eeg_backend.api.events import router as events_router
from eeg_backend.api.examination_configuration import router as configuration_router
from eeg_backend.api.exports import router as exports_router
from eeg_backend.api.firmware_upgrade import FirmwareJobs
from eeg_backend.api.firmware_upgrade import router as firmware_router
from eeg_backend.api.integration import router as integration_router
from eeg_backend.api.local_service import router as local_service_router
from eeg_backend.api.patients import router as patients_router
from eeg_backend.api.settings import router as settings_router
from eeg_backend.api.spectral_reports import router as spectral_reports_router
from eeg_backend.api.system_controls import router as system_controls_router
from eeg_backend.application.acquisition import AcquisitionManager
from eeg_backend.application.admin_messages import DISK_WRITE_FAILED, AdminMessages
from eeg_backend.application.audit import AuditService
from eeg_backend.application.exports import ExportManager
from eeg_backend.application.impedance import ImpedanceMonitor
from eeg_backend.application.integration import IntegrationService
from eeg_backend.application.spectral_reports import SpectralReports
from eeg_backend.application.system_controls import create_system_controls
from eeg_backend.domain.acquisition import AcquisitionError
from eeg_backend.domain.exports import ExportError
from eeg_backend.domain.patients import PatientError
from eeg_backend.infrastructure.persistence.audit_store import open_audit_store
from eeg_backend.infrastructure.persistence.database import build_engine
from eeg_backend.infrastructure.security.fields import FieldEncryptionError
from eeg_backend.runtime import release
from eeg_backend.runtime.diagnostics import elapsed_ms
from eeg_backend.runtime.gmssl import GmsslUnavailable
from eeg_backend.runtime.product_specs import product_profile
from eeg_backend.runtime.settings import Settings

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    desktop_context: dict | None = None,
    frontend_dir: Path | None = None,
    on_ready: Callable[[], None] | None = None,
    diagnostic_writer=None,
    health_timing_started: float | None = None,
) -> FastAPI:
    config = settings or Settings()
    try:
        release_info = release.read_release_info()
        backend_version = release_info.components.backend.version
        profile = product_profile(release_info.product_spec)
    except release.ReleaseInfoError:
        backend_version, profile = "0.0.0", None
    desktop_origin = None
    desktop_tls = bool(desktop_context and desktop_context.get("tls"))
    if desktop_context:
        scheme = "https" if desktop_tls else "http"
        desktop_origin = f"{scheme}://127.0.0.1:{desktop_context['port']}"
        if desktop_tls:
            config = config.model_copy(
                update={"allowed_origins": [desktop_origin], "cookie_secure": True}
            )
        else:
            config = config.model_copy(
                update={"allowed_origins": [*config.allowed_origins, desktop_origin]}
            )
    identity = (
        {k: desktop_context[k] for k in ("product", "protocol", "instance_id")}
        if desktop_context
        else {}
    )
    instance_id = identity.get("instance_id") or uuid4().hex
    health_timing_lock = Lock()

    @asynccontextmanager
    async def lifespan(instance: FastAPI):
        instance.state.engine = build_engine(config)
        instance.state.audit = AuditService(lambda: open_audit_store(config))
        instance.state.admin_messages = AdminMessages(
            config.database_path.parent / "messages.sqlite3"
        )
        instance.state.admin_messages.start(
            config, instance.state.audit, warning_bytes=config.disk_warning_bytes,
            diagnostics=diagnostic_writer,
        )
        instance.state.acquisition = AcquisitionManager(
            instance.state.engine, config, diagnostics=diagnostic_writer,
            audit=instance.state.audit, profile=profile,
            on_disk_error=lambda: instance.state.admin_messages.observe(
                DISK_WRITE_FAILED, "data", True,
            ),
        )
        instance.state.exports = ExportManager(
            instance.state.engine, config, diagnostics=diagnostic_writer,
            audit=instance.state.audit,
            exit_pending=lambda: instance.state.acquisition.desktop_exit_pending,
            on_disk_error=lambda: instance.state.admin_messages.observe(
                DISK_WRITE_FAILED, "data", True,
            ),
        )
        instance.state.firmware = FirmwareJobs(instance.state.acquisition, instance.state.audit)
        instance.state.impedance = ImpedanceMonitor(
            instance.state.acquisition, instance.state.firmware.busy,
        )
        instance.state.spectral_reports = SpectralReports(
            instance.state.engine, config,
            exit_pending=lambda: instance.state.acquisition.desktop_exit_pending,
        )
        acquisition_ready = inspect(instance.state.engine).has_table("acquisition_sessions")
        try:
            if acquisition_ready:
                instance.state.acquisition.recover()
            integration_ready = inspect(instance.state.engine).has_table(
                "integration_configuration"
            )
            instance.state.integration = None
            if integration_ready:
                instance.state.integration = IntegrationService(
                    instance.state.engine, instance.state.exports, settings=config,
                    audit=instance.state.audit,
                )
                if instance.state.integration.enabled():
                    instance.state.integration.start()
            if on_ready:
                with instance.state.engine.connect() as connection:
                    connection.execute(text("SELECT id FROM users LIMIT 1"))
                on_ready()
            yield
        finally:
            instance.state.impedance.shutdown()
            instance.state.spectral_reports.close()
            instance.state.firmware.shutdown()
            if getattr(instance.state, "integration", None):
                instance.state.integration.shutdown()
            instance.state.exports.shutdown()
            if acquisition_ready:
                instance.state.acquisition.shutdown()
            instance.state.admin_messages.close()
            instance.state.audit.close()
            instance.state.engine.dispose()

    instance = FastAPI(title="Digital EEG API", version=backend_version, lifespan=lifespan)
    instance.state.settings = config
    instance.state.desktop_runtime_file = (
        desktop_context.get("runtime_file") if desktop_context else None
    )
    instance.state.electron_profile = (
        config.database_path.parent / "electron-profile" if desktop_tls else None
    )
    instance.state.product_profile = profile
    instance.state.diagnostics = diagnostic_writer
    instance.state.system_controls = create_system_controls()
    instance.add_exception_handler(SQLAlchemyError, database_error_response)

    @instance.exception_handler(AcquisitionError)
    async def acquisition_error(_request: Request, error: AcquisitionError):
        return JSONResponse({"detail": error.message, "code": error.code}, status_code=error.status)

    instance.include_router(acquisition_router)
    instance.include_router(exports_router)
    instance.include_router(spectral_reports_router)

    @instance.exception_handler(ExportError)
    async def export_error(request: Request, error: ExportError):
        if error.code == "insufficient_space":
            request.app.state.admin_messages.observe(DISK_WRITE_FAILED, "data", True)
        return JSONResponse({"detail": error.message, "code": error.code}, status_code=error.status)

    @instance.exception_handler(PatientError)
    async def patient_error(_request: Request, error: PatientError):
        return JSONResponse({"detail": error.detail}, status_code=error.status)

    @instance.exception_handler(FieldEncryptionError)
    async def patient_protection_error(_request: Request, error: FieldEncryptionError):
        logger.error("Patient data protection failed: %s", type(error).__name__)
        return JSONResponse(
            {"detail": "患者数据暂不可用，请联系管理员检查数据保护配置"}, status_code=503,
        )

    @instance.exception_handler(GmsslUnavailable)
    async def password_service_error(_request: Request, error: GmsslUnavailable):
        logger.error("GmSSL runtime unavailable: %s", type(error).__name__)
        return JSONResponse({"detail": "密码服务暂不可用，请联系管理员"}, status_code=503)

    @instance.middleware("http")
    async def local_client_boundary(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if request.headers.get("x-eeg-client") != "desktop" or (
                origin is not None and origin not in config.allowed_origins
            ):
                return JSONResponse({"detail": "请求来源不受信任"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if (
            desktop_origin and not desktop_tls
            and request.method == "GET" and request.url.path == "/api/health"
        ):
            if request.headers.get("origin") in {"null", "file://"}:
                response.headers["Access-Control-Allow-Origin"] = request.headers["origin"]
                response.headers["Vary"] = "Origin"
        return response

    @instance.get("/api/heartbeat", tags=["system"])
    async def heartbeat():
        return {"status": "ok", "instance_id": instance_id}

    @instance.get("/api/health", tags=["system"])
    def health(request: Request):
        nonlocal health_timing_started
        try:
            with request.app.state.engine.connect() as connection:
                connection.execute(text("SELECT id FROM users LIMIT 1"))
        except SQLAlchemyError:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        if diagnostic_writer is not None and health_timing_started is not None:
            with health_timing_lock:
                if health_timing_started is not None:
                    diagnostic_writer.record(
                        "backend_ready", elapsed_ms=elapsed_ms(health_timing_started),
                    )
                    health_timing_started = None
        database_path = Path(request.app.state.engine.url.database).resolve()
        server = request.scope.get("server")
        backend_url = None
        if desktop_origin:
            backend_url = desktop_origin
        elif server:
            host, port = server
            host = f"[{host}]" if ":" in host else host
            backend_url = f"{request.url.scheme}://{host}:{port}"
        return {
            "status": "ok",
            "database_path": str(database_path),
            "backend_url": backend_url,
            **identity,
        }

    instance.include_router(router)
    instance.include_router(account_management_router)
    instance.include_router(firmware_router)
    instance.include_router(audit_router)
    instance.include_router(all_logs_router)
    instance.include_router(admin_messages_router)
    instance.include_router(local_service_router)
    if desktop_context or diagnostic_writer is not None:
        instance.include_router(diagnostics_router)
    if diagnostic_writer is not None:
        instance.state.performance_limit = PerformanceRateLimit()
        instance.include_router(performance_router)
    instance.include_router(integration_router)
    instance.include_router(patients_router)
    instance.include_router(events_router)
    instance.include_router(settings_router)
    instance.include_router(configuration_router)
    instance.include_router(system_controls_router)
    if frontend_dir is not None:

        @instance.api_route(
            "/api/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"]
        )
        def unknown_api(path: str):
            return JSONResponse({"detail": "接口不存在"}, status_code=404)

        instance.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
    instance.add_middleware(AuditCapture)
    return instance


app = create_app()
