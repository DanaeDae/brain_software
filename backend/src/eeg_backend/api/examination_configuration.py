from fastapi import APIRouter, Depends

from eeg_backend.api.auth import Database, require_user
from eeg_backend.application import examination_configuration as service
from eeg_backend.domain.examination_configuration import (
    DeviceInfo,
    DeviceInput,
    RecordConfiguration,
)

router = APIRouter(tags=["examination-configuration"], dependencies=[Depends(require_user)])


@router.get("/api/devices", response_model=list[DeviceInfo])
def devices(db: Database, include_disabled: bool = False):
    return service.list_devices(db, include_disabled)


@router.post("/api/devices", response_model=DeviceInfo, status_code=201)
def create_device(values: DeviceInput, db: Database):
    return service.save_device(db, values)


@router.put("/api/devices/{device_id}", response_model=DeviceInfo)
def update_device(device_id: int, values: DeviceInput, db: Database):
    return service.save_device(db, values, device_id)


@router.get(
    "/api/patients/{patient_id}/records/{record_id}/configuration",
    response_model=RecordConfiguration,
)
def record_configuration(patient_id: str, record_id: int, db: Database):
    return service.get_record_configuration(db, patient_id, record_id)
