"""Record only mapped business requests, with final ASGI transfer outcomes."""

import re
from uuid import uuid4

import anyio

from eeg_backend.application.audit import audit_event, audit_source

OPERATIONS = {
    ("POST", "/api/auth/login"): ("auth.login", "account"),
    ("PUT", "/api/auth/debug-mode"): ("auth.debug_mode", "account"),
    ("POST", "/api/auth/logout"): ("auth.logout", "account"),
    ("POST", "/api/auth/change-password"): ("auth.first_password", "account"),
    ("POST", "/api/auth/admin-change-password"): ("auth.change_password", "account"),
    ("POST", "/api/admin/users"): ("account.create", "account"),
    ("POST", "/api/admin/users/{user_id}/reset-password"): ("account.reset_password", "account"),
    ("PUT", "/api/admin/users/{user_id}/active"): ("account.set_active", "account"),
    ("GET", "/api/patients"): ("patient.list", "patient"),
    ("POST", "/api/patients"): ("patient.create", "patient"),
    ("POST", "/api/patients/delete"): ("patient.delete", "patient"),
    ("GET", "/api/patients/{patient_id}"): ("patient.detail", "patient"),
    ("PUT", "/api/patients/{patient_id}"): ("patient.edit", "patient"),
    ("GET", "/api/patients/records"): ("record.list", "record"),
    ("GET", "/api/patients/{patient_id}/records"): ("record.list", "patient"),
    ("GET", "/api/patients/{patient_id}/records/{record_id}"): ("record.detail", "record"),
    ("DELETE", "/api/patients/{patient_id}/records/{record_id}"): ("record.delete", "record"),
    ("GET", "/api/patients/{patient_id}/records/{record_id}/playback"): (
        "record.playback", "record",
    ),
    ("GET", "/api/patients/{patient_id}/records/{record_id}/download"): (
        "record.download", "record",
    ),
    ("POST", "/api/patients/{patient_id}/records/{record_id}/exports"): (
        "export.request", "record",
    ),
    ("POST", "/api/exports/batch"): ("export.request", "export"),
    ("GET", "/api/exports/{job_id}/download"): ("export.download", "export"),
    ("POST", "/api/patients/{patient_id}/records/{record_id}/spectral-reports"): (
        "report.request", "record",
    ),
    ("POST", "/api/spectral-reports/{report_id}/pdf"): ("report.prepare_pdf", "record"),
    ("GET", "/api/spectral-reports/{report_id}/pdf/{artifact_id}/download"): (
        "report.download", "record",
    ),
    ("POST", "/api/acquisition/sessions/{session_id}/start"): ("acquisition.start", "acquisition"),
    ("POST", "/api/acquisition/sessions/{session_id}/pause"): ("acquisition.pause", "acquisition"),
    ("POST", "/api/acquisition/sessions/{session_id}/resume"): (
        "acquisition.resume", "acquisition",
    ),
    ("PUT", "/api/acquisition/sessions/{session_id}/channel-inputs"): (
        "acquisition.channel_inputs", "acquisition",
    ),
    ("POST", "/api/acquisition/sessions/{session_id}/markers"): (
        "acquisition.marker", "acquisition",
    ),
    ("POST", "/api/settings/acquisition-box/pairing"): ("acquisition_box.pair", "device"),
    ("DELETE", "/api/settings/acquisition-box/pairing"): ("acquisition_box.unpair", "device"),
    ("PUT", "/api/admin/integration/config"): ("integration.configure", "integration"),
    ("POST", "/api/admin/integration/clients"): ("integration.create", "application"),
    ("PUT", "/api/admin/integration/clients/{identity}"): ("integration.update", "application"),
    ("PUT", "/api/admin/integration/clients/{identity}/active"): (
        "integration.set_active", "application",
    ),
    ("POST", "/api/admin/integration/clients/{identity}/rotate"): (
        "integration.rotate", "application",
    ),
    ("GET", "/integration/v1/files"): ("integration.download", "record"),
    ("GET", "/api/admin/audit/events"): ("audit.query", "audit"),
    ("GET", "/api/admin/audit/export"): ("audit.export", "audit"),
    ("GET", "/api/admin/logs/events"): ("audit.query", "audit"),
    ("GET", "/api/admin/logs/bundle"): ("audit.export", "audit"),
    ("POST", "/api/admin/audit/verify"): ("audit.verify", "audit"),
}
TRANSFERS = {
    "record.download", "export.download", "integration.download", "audit.export", "report.download",
}
SAFE_ID = re.compile(r"(?:[0-9]{1,32}|[0-9a-fA-F-]{36})")
ROUTES = tuple(
    (method, template, re.compile(re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(template))))
    for method, template in OPERATIONS
)


def operation_for(scope):
    route = getattr(scope.get("route"), "path", None)
    if route is None:
        route = next((
            template for method, template, pattern in ROUTES
            if method == scope["method"] and pattern.fullmatch(scope["path"])
        ), None)
    return OPERATIONS.get((scope["method"], route))


class AuditCapture:
    def __init__(self, app, service=None):
        self.app = app
        self.service = service

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        service = self.service
        if service is None:
            service = getattr(scope["app"].state, "audit", None)
        if service is None:
            return await self.app(scope, receive, send)
        state = scope.setdefault("state", {})
        operation_id = uuid4().hex
        state["audit_operation"] = operation_id
        status = None
        complete = False
        content_length = None
        sent = 0
        failed = False
        disconnected = False
        finishing = False

        def event(result):
            operation = operation_for(scope)
            if operation is None:
                return
            action, kind = operation
            principal = state.get("principal")
            actor_type, actor = state.get("audit_actor", ("anonymous", ""))
            if principal is not None:
                actor_type, actor = "application", str(principal.id)
            object_id = state.get("audit_object", "")
            if isinstance(object_id, tuple):
                objects = object_id
            else:
                objects = (object_id,)
            if not object_id:
                for key in (
                    "record_id", "patient_id", "user_id", "job_id", "session_id", "identity",
                ):
                    value = str(scope.get("path_params", {}).get(key, ""))
                    if SAFE_ID.fullmatch(value):
                        objects = (value,)
                        break
            reason = state.get("audit_reason", f"http_{status}" if status else "")
            if result is None:
                if status is None or status >= 500 or reason == "integrity_failed":
                    result = "failed"
                elif status in (401, 403, 429) or reason == "account_locked":
                    result = "denied"
                elif status == 499:
                    result = "interrupted"
                elif status >= 400:
                    result = "failed"
                elif action in TRANSFERS:
                    result = (
                        ("range_sent" if status == 206 else "sent")
                        if complete and not failed and not disconnected
                        and (content_length is None or sent == content_length)
                        else "interrupted"
                    )
                else:
                    result = "success"
            elif action not in TRANSFERS:
                return
            for identity in objects:
                audit_event(
                    service, action, kind, identity, actor_type=actor_type, actor=actor,
                    source=audit_source(scope), result=result, reason=reason,
                    operation_id=state.get("audit_related", operation_id),
                )

        async def audited_send(message):
            nonlocal status, complete, sent, content_length, finishing
            kind = message["type"]
            if kind == "http.response.start":
                status = message["status"]
                for key, value in message.get("headers", ()):
                    if key.lower() == b"content-length" and value.isdigit():
                        content_length = int(value)
                if 200 <= status < 300:
                    event("started")
            if kind == "http.response.body":
                finishing = not message.get("more_body", False)
            await send(message)
            if kind == "http.response.body":
                sent += len(message.get("body", b""))
                complete = not message.get("more_body", False)

        async def watched_receive():
            nonlocal disconnected
            message = await receive()
            if message["type"] == "http.disconnect" and not complete and not finishing:
                disconnected = True
            return message

        async def watch_file_disconnect():
            while not complete:
                message = await watched_receive()
                if message["type"] == "http.disconnect":
                    return

        try:
            # FileResponse must pass through body frames so a completed send is observable.
            requested = operation_for(scope)
            if requested and requested[0] in TRANSFERS and "http.response.pathsend" in scope.get(
                "extensions", {}
            ):
                scope = {**scope, "extensions": {
                    key: value for key, value in scope["extensions"].items()
                    if key != "http.response.pathsend"
                }}
            if requested and requested[0] in {"record.download", "export.download"}:
                # These FileResponse routes never read a request body. Streaming
                # integration already owns its receive channel for disconnects.
                async with anyio.create_task_group() as tasks:
                    tasks.start_soon(watch_file_disconnect)
                    try:
                        await self.app(scope, watched_receive, audited_send)
                    finally:
                        tasks.cancel_scope.cancel()
            else:
                await self.app(scope, watched_receive, audited_send)
        except BaseException:
            failed = True
            raise
        finally:
            event(None)
