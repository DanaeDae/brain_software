"""Authenticated controls and bounded, disposable waveform preview."""

import asyncio
import json
import time
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from eeg_backend.api.auth import COOKIE_NAME, require_user
from eeg_backend.application.auth import (
    is_builtin_admin,
    requires_password_change,
    session_identity,
    session_user,
)
from eeg_backend.domain.acquisition import (
    ACTIVE_STATES,
    DEFAULT_BANDPASS_ORDER,
    AcquisitionError,
    ChannelInputSettings,
    ChannelInputState,
    LiveMarkerInput,
    Marker,
    PrepareSessionInput,
    SessionView,
)
from eeg_backend.domain.auth import PublicUser
from eeg_backend.infrastructure.persistence.models import AcquisitionSession

router = APIRouter(prefix="/api/acquisition/sessions", tags=["acquisition"])
User = Annotated[PublicUser, Depends(require_user)]


def _debug_access(request: Request, user: PublicUser) -> bool:
    with Session(request.app.state.engine) as db:
        identity = session_identity(db, request.cookies.get(COOKIE_NAME))
        if identity is None:
            return False
        account, login = identity
        return (
            account.id == user.id and login.advanced_access and is_builtin_admin(account)
            and not requires_password_change(account)
        )


def _require_debug_access(request: Request, user: User) -> PublicUser:
    if not _debug_access(request, user):
        raise HTTPException(403, "请先开启暗门调试模式。")
    return user


DebugUser = Annotated[PublicUser, Depends(_require_debug_access)]


@router.post("", response_model=SessionView, status_code=201)
def prepare(values: PrepareSessionInput, request: Request, user: User):
    manager = request.app.state.acquisition
    with manager.lock:
        if request.app.state.firmware.busy():
            raise HTTPException(409, "采集盒正在进行固件操作，请稍后开始采集。")
        with Session(request.app.state.engine) as db:
            identity = session_identity(db, request.cookies.get(COOKIE_NAME))
            if identity is None:
                raise HTTPException(401, "请先登录或重新登录")
            current, login = identity
            if current.id != user.id or requires_password_change(current):
                raise HTTPException(401, "请先登录或重新登录")
            filters = values.preview_filters
            if filters and (
                (filters.low_hz is None) != (filters.high_hz is None)
                or filters.bandpass_order not in (None, DEFAULT_BANDPASS_ORDER)
            ) and not (login.advanced_access and is_builtin_admin(current)):
                raise HTTPException(403, "单侧截止频率和滤波阶数调整仅在暗门调试模式下可用。")
        return manager.prepare(user.id, values)


@router.get("/active", response_model=SessionView | None)
def active(request: Request, user: User):
    return request.app.state.acquisition.active(user.id)


@router.get("/exit-status")
def exit_status(request: Request):
    # Public, non-identifying boolean only: an expired login must not silently end a recording.
    with Session(request.app.state.engine) as db:
        user = session_user(db, request.cookies.get(COOKIE_NAME))
        if user and requires_password_change(user):
            raise HTTPException(403, "请先修改密码")
        active = db.scalar(
            select(AcquisitionSession.id)
            .where(AcquisitionSession.state.in_(ACTIVE_STATES))
            .limit(1)
        )
        if request.app.state.firmware.busy():
            return {"active": True, "firmware": True}
        if request.app.state.acquisition.impedance_in_progress.is_set():
            return {"active": True, "impedance": True}
        return {"active": active is not None}


@router.get("/{session_id}", response_model=SessionView)
def get(session_id: str, request: Request, user: User):
    return request.app.state.acquisition.get(user.id, session_id)


@router.post("/{session_id}/start", response_model=SessionView)
def start(session_id: str, request: Request, user: User):
    result = request.app.state.acquisition.start(user.id, session_id)
    request.state.audit_related = result.id
    return result


@router.post("/{session_id}/stop", response_model=SessionView)
def stop(session_id: str, request: Request, user: User):
    return request.app.state.acquisition.stop(user.id, session_id)


@router.post("/{session_id}/pause", response_model=SessionView)
def pause(session_id: str, request: Request, user: User):
    request.state.audit_related = session_id
    return request.app.state.acquisition.set_paused(user.id, session_id, paused=True)


@router.post("/{session_id}/resume", response_model=SessionView)
def resume(session_id: str, request: Request, user: User):
    request.state.audit_related = session_id
    return request.app.state.acquisition.set_paused(
        user.id, session_id, paused=False, allow_test_input=_debug_access(request, user),
    )


@router.get("/{session_id}/channel-inputs", response_model=ChannelInputState)
def read_channel_inputs(session_id: str, request: Request, user: DebugUser):
    return request.app.state.acquisition.get_channel_inputs(user.id, session_id)


@router.put("/{session_id}/channel-inputs", response_model=ChannelInputState)
def update_channel_inputs(
    session_id: str, values: ChannelInputSettings, request: Request, user: DebugUser,
):
    result = request.app.state.acquisition.set_channel_inputs(user.id, session_id, values)
    test_channels = ",".join(
        str(index) for index, value in enumerate(result.input_types, 1) if value == "test"
    )
    request.state.audit_reason = f"test_channels={test_channels}" if test_channels else "normal"
    return result


class MarkerInput(BaseModel, extra="forbid"):
    value: float = Field(allow_inf_nan=False)

    @field_validator("value")
    @classmethod
    def nonzero(cls, value):
        if value == 0:
            raise ValueError("标记值不能为零")
        return value


@router.post("/{session_id}/markers", response_model=Marker, status_code=201, responses={204: {}})
def marker(session_id: str, values: LiveMarkerInput | MarkerInput, request: Request, user: User):
    manager = request.app.state.acquisition
    if isinstance(values, MarkerInput):
        manager.marker(user.id, session_id, values.value)
        return Response(status_code=204)
    return manager.mark_event(user.id, session_id, values)


@router.websocket("/{session_id}/stream")
async def stream(socket: WebSocket, session_id: str):
    settings = socket.app.state.settings
    if socket.headers.get("origin") not in settings.allowed_origins:
        await socket.close(code=1008)
        return

    def authenticated_user():
        with Session(socket.app.state.engine) as db:
            user = session_user(db, socket.cookies.get(COOKIE_NAME))
            return user.id if user and not requires_password_change(user) else None

    user_id = authenticated_user()
    manager = socket.app.state.acquisition
    try:
        if user_id is None:
            raise AcquisitionError("unauthorized", "请重新登录", 401)
        view = manager.get(user_id, session_id)
    except AcquisitionError:
        await socket.close(code=1008)
        return
    await socket.accept()

    async def send(kind, payload):
        await socket.send_json(
            {"schema_version": 1, "session_id": session_id, "type": kind, "payload": payload}
        )

    last_sequence = None
    last_state = None
    last_marker_uid = None
    last_pauses = []
    last_auth = time.monotonic()
    fft_enabled = False
    fft_subscriber = object()
    try:
        await send("descriptor", view.descriptor.model_dump() if view.descriptor else None)
        while True:
            now = time.monotonic()
            if now - last_auth >= 1:
                if authenticated_user() != user_id:
                    await socket.close(code=1008)
                    return
                last_auth = now
            view = manager.get(user_id, session_id)
            live_markers = manager.live_markers(session_id)
            if live_markers and live_markers[-1].event.marker_uid != last_marker_uid:
                first = next((i + 1 for i, marker in enumerate(live_markers)
                              if marker.event.marker_uid == last_marker_uid), 0)
                await send("markers", [marker.model_dump() for marker in live_markers[first:]])
                last_marker_uid = live_markers[-1].event.marker_uid
            state = (view.state, view.pause_revision)
            if state != last_state:
                await send("state", view.model_dump(mode="json"))
                last_state = state
            for preview in manager.previews_after(session_id, last_sequence):
                if "window" in preview or "batch" in preview:
                    pauses = preview.get("pause_samples", [])
                    if pauses != last_pauses:
                        await send("preview_pauses", pauses)
                        last_pauses = pauses
                if "window" in preview:
                    if preview.get("gap_samples"):
                        await send("preview_gaps", preview["gap_samples"])
                    await socket.send_bytes(preview["window"])
                elif "batch" in preview:
                    await send("preview", {
                        **preview["batch"],
                        "preview_skipped_batches": preview["preview_skipped_batches"],
                    })
                if fft_enabled and "fft" in preview:
                    await send("fft", preview["fft"])
                last_sequence = preview["batch_sequence"]
            # Receive disconnects even when ready/completed has no new samples.
            try:
                message = await asyncio.wait_for(socket.receive(), timeout=0.05)
                if message["type"] == "websocket.disconnect":
                    return
                command = message.get("text")
                if command is not None and len(command) <= 64:
                    try:
                        value = json.loads(command)
                    except ValueError:
                        continue
                    if isinstance(value, dict) and value.get("type") == "fft":
                        enabled = value.get("enabled")
                        if type(enabled) is bool and enabled != fft_enabled:
                            fft_enabled = enabled
                            manager.set_fft_subscription(session_id, fft_subscriber, enabled)
            except TimeoutError:
                pass
    except (WebSocketDisconnect, RuntimeError):
        return
    finally:
        if fft_enabled:
            manager.set_fft_subscription(session_id, fft_subscriber, False)
