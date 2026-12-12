from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from eeg_backend.api.account_management import Admin

router = APIRouter(prefix="/api/admin/messages", tags=["admin-messages"])
MessageKind = Literal["disk_low", "disk_full", "disk_write_failed", "service", "audit", "audit_gap"]


@router.get("")
def messages(
    request: Request, _admin: Admin, page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20, active_only: bool = False,
    active: bool | None = None, read: bool | None = None, kind: MessageKind | None = None,
):
    return request.app.state.admin_messages.page(
        page=page, page_size=page_size, active_only=active_only,
        active=active, read=read, kind=kind,
    )


@router.put("/{message_id}/read", status_code=204)
def read(message_id: str, request: Request, _admin: Admin):
    if not request.app.state.admin_messages.mark_read(message_id):
        raise HTTPException(404, "消息不存在")
