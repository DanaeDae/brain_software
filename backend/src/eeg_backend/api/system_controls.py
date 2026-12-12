import shutil

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from eeg_backend.api.auth import require_user
from eeg_backend.domain.system_controls import (
    BrightnessInput,
    ControlsState,
    DisplayState,
    SystemControlError,
    VolumeInput,
    VolumeState,
)
from eeg_backend.platform.windows.system_information import (
    SystemInformation,
    read_system_information,
)

router = APIRouter(
    prefix="/api/system/controls", tags=["system-controls"], dependencies=[Depends(require_user)]
)


class DiskInformation(BaseModel):
    total_bytes: int
    used_bytes: int
    available_bytes: int


@router.get("/disk", response_model=DiskInformation)
def read_disk(request: Request):
    try:
        usage = shutil.disk_usage(request.app.state.settings.data_dir)
    except OSError:
        raise HTTPException(503, "磁盘空间暂时无法读取") from None
    return DiskInformation(
        total_bytes=usage.total, used_bytes=usage.used, available_bytes=usage.free
    )


@router.get("/information", response_model=SystemInformation)
def read_information():
    return read_system_information()


async def call(request: Request, operation: str, *args):
    try:
        return await request.app.state.system_controls.call(operation, *args)
    except SystemControlError as error:
        raise HTTPException(error.status, error.message) from None


@router.get("", response_model=ControlsState)
async def read_controls(request: Request):
    return await call(request, "read")


@router.put("/volume", response_model=VolumeState)
async def set_volume(values: VolumeInput, request: Request):
    return await call(request, "set_volume", values.value, values.device_id)


@router.put("/brightness", response_model=DisplayState)
async def set_brightness(values: BrightnessInput, request: Request):
    return await call(request, "set_brightness", values.value, values.display_id)
