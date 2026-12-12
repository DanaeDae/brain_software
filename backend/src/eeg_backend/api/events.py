from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from eeg_backend.api.auth import Database, require_user
from eeg_backend.application import events
from eeg_backend.domain.auth import PublicUser
from eeg_backend.domain.events import (
    EventDefinitionBatch,
    EventDefinitionRead,
    MarkerCreate,
    MarkerDelete,
    MarkerMove,
    MarkerPage,
    MarkerQuery,
    MarkerRead,
)

router = APIRouter(tags=["events"], dependencies=[Depends(require_user)])
User = Annotated[PublicUser, Depends(require_user)]
BASE = "/api/patients/{patient_id}/records/{record_id}/markers"


@router.get("/api/settings/events", response_model=list[EventDefinitionRead])
def definitions(db: Database):
    return events.list_definitions(db)


@router.post("/api/settings/events/batch", response_model=list[EventDefinitionRead])
def save(values: EventDefinitionBatch, db: Database, user: User):
    return events.save_definitions(db, user.id, values)


@router.get(BASE, response_model=MarkerPage)
def listing(
    patient_id: str,
    record_id: int,
    query: Annotated[MarkerQuery, Query()],
    request: Request,
    db: Database,
):
    return events.list_markers(db, request.app.state.settings, patient_id, record_id, query)


@router.post(BASE, response_model=MarkerRead, status_code=201)
def create(
    patient_id: str,
    record_id: int,
    values: MarkerCreate,
    request: Request,
    response: Response,
    db: Database,
    user: User,
):
    row, created = events.create_marker(
        db, request.app.state.settings, user.id, patient_id, record_id, values
    )
    response.status_code = 201 if created else 200
    return row


@router.patch(BASE + "/{marker_uid}", response_model=MarkerRead)
def move(
    patient_id: str,
    record_id: int,
    marker_uid: UUID,
    values: MarkerMove,
    request: Request,
    db: Database,
    user: User,
):
    return events.move_marker(
        db, request.app.state.settings, user.id, patient_id, record_id, str(marker_uid), values
    )


@router.delete(BASE + "/{marker_uid}", status_code=204)
def delete(
    patient_id: str,
    record_id: int,
    marker_uid: UUID,
    values: MarkerDelete,
    request: Request,
    db: Database,
    user: User,
):
    events.delete_marker(
        db, request.app.state.settings, user.id, patient_id, record_id, str(marker_uid), values
    )
    return Response(status_code=204)
