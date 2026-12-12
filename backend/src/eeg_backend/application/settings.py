import time

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from eeg_backend.domain.settings import (
    AcquisitionBoxInfo,
    AcquisitionBoxInput,
    BandpassPresetInfo,
    BandpassPresetInput,
    InstitutionInfo,
    InstitutionInput,
    MontageInfo,
    MontageInput,
    ScreenCalibrationInfo,
    ScreenCalibrationInput,
)
from eeg_backend.infrastructure.persistence.models import (
    AcquisitionBoxSettings,
    BandpassPreset,
    Device,
    InstitutionProfile,
    MontageScheme,
    ScreenCalibration,
)


class BandpassPresetConflict(Exception):
    pass


def list_bandpass_presets(db: Session) -> list[BandpassPresetInfo]:
    return [
        BandpassPresetInfo.model_validate(row)
        for row in db.scalars(select(BandpassPreset).order_by(BandpassPreset.id))
    ]


def save_bandpass_preset(db: Session, values: BandpassPresetInput) -> BandpassPresetInfo:
    try:
        db.execute(text("BEGIN IMMEDIATE"))
        row = db.scalar(select(BandpassPreset).where(BandpassPreset.name == values.name))
        if row is not None:
            if (row.low_hz, row.high_hz, row.bandpass_order) != (
                values.low_hz, values.high_hz, values.bandpass_order,
            ):
                raise BandpassPresetConflict("方案名称已存在，请使用其他名称")
        else:
            if db.scalar(select(func.count()).select_from(BandpassPreset)) >= 10:
                raise BandpassPresetConflict("最多可保存 10 种带通方案")
            row = BandpassPreset(**values.model_dump())
            db.add(row)
            db.flush()
        result = BandpassPresetInfo.model_validate(row)
        db.commit()
        return result
    except (SQLAlchemyError, BandpassPresetConflict):
        db.rollback()
        raise


def get_institution(db: Session) -> InstitutionInfo:
    row = db.get(InstitutionProfile, 1)
    if row is None:
        raise SQLAlchemyError("Institution singleton missing; run database migrations")
    return InstitutionInfo.model_validate(row)


def save_institution(db: Session, values: InstitutionInput, user_id: int) -> InstitutionInfo:
    try:
        row = db.execute(
            update(InstitutionProfile)
            .where(InstitutionProfile.id == 1)
            .values(
                institution_name=values.institution_name,
                department_name=values.department_name,
                updated_at=int(time.time()),
                updated_by=user_id,
            )
            .returning(InstitutionProfile),
            execution_options={"populate_existing": True},
        ).scalar_one_or_none()
        if row is None:
            raise SQLAlchemyError("Institution singleton missing; run database migrations")
        result = InstitutionInfo.model_validate(row)
        db.commit()
        return result
    except SQLAlchemyError:
        db.rollback()
        raise


def list_screen_calibrations(db: Session) -> list[ScreenCalibrationInfo]:
    return [
        ScreenCalibrationInfo.model_validate(row)
        for row in db.scalars(select(ScreenCalibration).order_by(ScreenCalibration.id))
    ]


def save_screen_calibration(
    db: Session, values: ScreenCalibrationInput, user_id: int
) -> ScreenCalibrationInfo:
    try:
        fields = values.model_dump() | {"updated_at": int(time.time()), "updated_by": user_id}
        statement = insert(ScreenCalibration).values(**fields)
        db.execute(statement.on_conflict_do_update(index_elements=["context_key"], set_=fields))
        row = db.scalar(
            select(ScreenCalibration)
            .where(ScreenCalibration.context_key == values.context_key)
            .execution_options(populate_existing=True)
        )
        result = ScreenCalibrationInfo.model_validate(row)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def import_screen_calibrations(
    db: Session, items: list[ScreenCalibrationInput], user_id: int
) -> list[ScreenCalibrationInfo]:
    try:
        for item in items:
            statement = insert(ScreenCalibration).values(
                **item.model_dump(), updated_at=int(time.time()), updated_by=user_id
            )
            db.execute(statement.on_conflict_do_nothing(index_elements=["context_key"]))
        result = list_screen_calibrations(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def get_acquisition_box(db: Session) -> AcquisitionBoxInfo:
    row = db.get(AcquisitionBoxSettings, 1)
    if row is None:
        raise SQLAlchemyError("Acquisition box singleton missing; run database migrations")
    return AcquisitionBoxInfo.model_validate(row)


class AcquisitionBoxConflict(Exception):
    pass


def save_acquisition_box(
    db: Session,
    values: AcquisitionBoxInput | None,
    user_id: int,
    *,
    expected_device_id: int | None = None,
) -> AcquisitionBoxInfo:
    # None explicitly unpairs; the search configuration remains intact.
    fields = (
        values.model_dump() if values is not None else {"paired_device_id": None, "paired_at": None}
    )
    try:
        if values is None:
            db.execute(text("BEGIN IMMEDIATE"))
            previous_id = db.scalar(select(AcquisitionBoxSettings.paired_device_id).where(
                AcquisitionBoxSettings.id == 1,
            ))
        statement = update(AcquisitionBoxSettings).where(AcquisitionBoxSettings.id == 1)
        if values is None and expected_device_id is not None:
            statement = statement.where(or_(
                AcquisitionBoxSettings.paired_device_id == expected_device_id,
                AcquisitionBoxSettings.paired_device_id.is_(None),
            ))
        row = db.execute(
            statement
            .values(
                **fields,
                updated_at=int(time.time()),
                updated_by=user_id,
            )
            .returning(AcquisitionBoxSettings),
            execution_options={"populate_existing": True},
        ).scalar_one_or_none()
        if row is None:
            if expected_device_id is not None:
                raise AcquisitionBoxConflict("当前配对已变化，请重新打开采集盒设置后确认。")
            raise SQLAlchemyError("Acquisition box singleton missing; run database migrations")
        if values is None and previous_id is not None:
            db.execute(update(Device).where(Device.id == previous_id).values(
                firmware_pairing_allowed=False,
            ))
        result = AcquisitionBoxInfo.model_validate(row)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


class MontageConflict(Exception):
    pass


MONTAGE_DUPLICATE_NAME = "方案名称重复，请更换"
MONTAGE_UNSUPPORTED_CHANNELS = "当前产品规格不支持此导联方案的通道数"


def list_montages(db: Session) -> list[MontageInfo]:
    return [
        MontageInfo.model_validate(row)
        for row in db.scalars(select(MontageScheme).order_by(MontageScheme.name))
    ]


def save_montage(
    db: Session, scheme_id: str, values: MontageInput,
    allowed_channels: tuple[int, ...] = (8, 16, 32),
) -> MontageInfo:
    if values.channel_count not in allowed_channels:
        raise MontageConflict(MONTAGE_UNSUPPORTED_CHANNELS)
    if values.name == "内置方案":
        raise MontageConflict(MONTAGE_DUPLICATE_NAME)
    fields = values.model_dump(exclude={"version"})
    try:
        if values.version == 0:
            statement = (
                insert(MontageScheme)
                .values(id=scheme_id, **fields, version=1)
                .on_conflict_do_nothing()
            )
        else:
            statement = (
                update(MontageScheme)
                .where(
                    MontageScheme.id == scheme_id, MontageScheme.version == values.version,
                    MontageScheme.channel_count.in_(allowed_channels),
                )
                .values(**fields, version=values.version + 1)
            )
        changed = db.execute(statement).rowcount
        row = db.get(MontageScheme, scheme_id)
        if row is None:
            if values.version == 0:
                raise MontageConflict(MONTAGE_DUPLICATE_NAME)
            raise MontageConflict("导联方案已变更，请重新打开设置后编辑")
        result = MontageInfo.model_validate(row)
        if result.channel_count not in allowed_channels:
            raise MontageConflict(MONTAGE_UNSUPPORTED_CHANNELS)
        if not changed and any(getattr(result, key) != value for key, value in fields.items()):
            raise MontageConflict("导联方案已变更，请重新打开设置后编辑")
        db.commit()
        return result
    except IntegrityError as error:
        db.rollback()
        if "UNIQUE constraint failed: montage_schemes.name" in str(error.orig):
            raise MontageConflict(MONTAGE_DUPLICATE_NAME) from None
        raise
    except (SQLAlchemyError, MontageConflict):
        db.rollback()
        raise


def delete_montage(
    db: Session, scheme_id: str, version: int, allowed_channels: tuple[int, ...] = (8, 16, 32),
) -> None:
    try:
        changed = db.execute(
            delete(MontageScheme).where(
                MontageScheme.id == scheme_id, MontageScheme.version == version,
                MontageScheme.channel_count.in_(allowed_channels),
            )
        ).rowcount
        if not changed:
            row = db.get(MontageScheme, scheme_id)
            if row is not None:
                if row.channel_count not in allowed_channels:
                    raise MontageConflict(MONTAGE_UNSUPPORTED_CHANNELS)
                raise MontageConflict("导联方案已变更，请重新打开设置后删除")
        db.commit()
    except (SQLAlchemyError, MontageConflict):
        db.rollback()
        raise
