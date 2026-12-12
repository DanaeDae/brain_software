from datetime import date
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from eeg_backend.domain.acquisition import ACTIVE_STATES
from eeg_backend.infrastructure.security.patient_data import PatientField, install_patient_events


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="doctor", server_default="doctor")
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[int] = mapped_column(Integer, default=0)


class LoginSession(Base):
    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[int] = mapped_column(Integer, index=True)
    advanced_access: Mapped[bool] = mapped_column(Boolean, server_default=text("0"))


class InstitutionProfile(Base):
    __tablename__ = "institution_profile"
    __table_args__ = (CheckConstraint("id = 1", name="ck_institution_singleton"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    institution_name: Mapped[str] = mapped_column(String(128), server_default="")
    department_name: Mapped[str] = mapped_column(String(128), server_default="")
    updated_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class IdentityConfiguration(Base):
    __tablename__ = "identity_configuration"
    __table_args__ = (CheckConstraint("id = 1", name="ck_identity_singleton"),)
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    node_uid: Mapped[str] = mapped_column(String(36), default=lambda: str(uuid4()), unique=True)
    institution_code: Mapped[str | None] = mapped_column(String(12), nullable=True)
    workstation_code: Mapped[str | None] = mapped_column(String(12), nullable=True)
    configured_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    configured_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class IdentitySequence(Base):
    __tablename__ = "identity_sequences"
    node_uid: Mapped[str] = mapped_column(String(36), primary_key=True)
    day: Mapped[str] = mapped_column(String(8), primary_key=True)
    kind: Mapped[str] = mapped_column(String(1), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer)


class PatientSequence(Base):
    __tablename__ = "patient_sequences"

    day: Mapped[str] = mapped_column(String(8), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer)


class PatientCreateRequest(Base):
    __tablename__ = "patient_create_requests"
    request_key: Mapped[str] = mapped_column(String(36), primary_key=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"))


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        Index("ix_patients_active_name", "name_index", sqlite_where=text("deleted_at IS NULL")),
        Index("ix_patients_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_uid: Mapped[str] = mapped_column(String(36), unique=True, default=lambda: str(uuid4()))
    patient_code: Mapped[str] = mapped_column(
        String(64), unique=True, default=lambda ctx: ctx.get_current_parameters()["id"]
    )
    origin_node_uid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    _legacy_name: Mapped[str] = mapped_column("name", String(64), default="")
    _legacy_display_name: Mapped[str] = mapped_column("display_name", String(80), default="")
    _legacy_birth_date: Mapped[date] = mapped_column("birth_date", Date, default=date(1900, 1, 1))
    _legacy_sex: Mapped[str] = mapped_column("sex", String(10), default="unknown")
    _legacy_disease_type: Mapped[str] = mapped_column("disease_type", String(100), default="")
    _legacy_onset_date: Mapped[date | None] = mapped_column("onset_date", Date, nullable=True)
    _legacy_clinical_notes: Mapped[str] = mapped_column("clinical_notes", Text, default="")
    private_data: Mapped[str] = mapped_column(Text, default="", server_default="")
    name_index: Mapped[str] = mapped_column(String(64), default="", server_default="")
    name = PatientField("name")
    display_name = PatientField("display_name")
    birth_date = PatientField("birth_date")
    sex = PatientField("sex")
    disease_type = PatientField("disease_type")
    onset_date = PatientField("onset_date")
    clinical_notes = PatientField("clinical_notes")
    created_at: Mapped[int] = mapped_column(Integer)
    deleted_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PatientNameTerm(Base):
    __tablename__ = "patient_name_terms"
    __table_args__ = (Index("ix_patient_name_terms_token", "token"),)
    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), primary_key=True,
    )
    token: Mapped[str] = mapped_column(String(64), primary_key=True)


install_patient_events(Patient, PatientNameTerm)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("channel_count > 0", name="ck_devices_channels"),
        CheckConstraint("default_sample_rate > 0", name="ck_devices_sample_rate"),
        CheckConstraint(
            "connection_port IS NULL OR connection_port BETWEEN 1 AND 65535",
            name="ck_devices_connection_port",
        ),
        Index(
            "uq_devices_serial",
            "serial_number",
            unique=True,
            sqlite_where=text("serial_number IS NOT NULL"),
        ),
        Index(
            "uq_devices_ab32_udn",
            "ab32_udn",
            unique=True,
            sqlite_where=text("ab32_udn IS NOT NULL"),
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    device_type: Mapped[str] = mapped_column(String(128))
    serial_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ab32_udn: Mapped[str | None] = mapped_column(String(41), nullable=True)
    firmware_pairing_allowed: Mapped[bool] = mapped_column(Boolean, server_default=text("0"))
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    connection_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channel_count: Mapped[int] = mapped_column(Integer)
    default_sample_rate: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[int] = mapped_column(Integer)
    disabled_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AcquisitionSession(Base):
    __tablename__ = "acquisition_sessions"
    __table_args__ = (
        Index(
            "uq_acquisition_active_slot",
            "active_slot",
            unique=True,
            sqlite_where=text(f"state IN {ACTIVE_STATES!r}"),
        ),
        Index("uq_acquisition_request", "owner_id", "request_key", unique=True),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    examination_uid: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True)
    examination_code: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    origin_node_uid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"))
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))
    request_key: Mapped[str] = mapped_column(String(36))
    active_slot: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(32))
    descriptor: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    sample_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ended_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paused_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    paused_seconds: Mapped[float] = mapped_column(Float, server_default="0")
    pause_revision: Mapped[int] = mapped_column(Integer, server_default="0")

    @property
    def source_type(self) -> str:
        source = (self.descriptor or {}).get("source_type")
        return source or (self.snapshot or {}).get("source_type", "synthetic")


class Examination(Base):
    __tablename__ = "examinations"
    __table_args__ = (
        CheckConstraint(
            (
                "(device_id IS NULL AND device_snapshot IS NULL) OR "
                "(device_id IS NOT NULL AND device_snapshot IS NOT NULL)"
            ),
            name="ck_examinations_configuration_complete",
        ),
        CheckConstraint("recorded_at >= 0", name="ck_examinations_recorded_at_nonnegative"),
        CheckConstraint("duration_seconds > 0", name="ck_examinations_duration_positive"),
        CheckConstraint("channel_count >= 0", name="ck_examinations_channel_nonnegative"),
        CheckConstraint("sample_rate > 0", name="ck_examinations_sample_rate_positive"),
        CheckConstraint("size_bytes >= 0", name="ck_examinations_size_nonnegative"),
        Index(
            "ix_examinations_active_patient_time",
            "patient_id",
            "recorded_at",
            "id",
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_examinations_active_time",
            "recorded_at",
            "id",
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    examination_uid: Mapped[str] = mapped_column(
        String(36), unique=True, default=lambda: str(uuid4())
    )
    origin_node_uid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    acquisition_session_id: Mapped[str | None] = mapped_column(
        ForeignKey("acquisition_sessions.id"), nullable=True, unique=True
    )
    source_type: Mapped[str] = mapped_column(String(16), default="legacy", server_default="legacy")
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    device_name: Mapped[str] = mapped_column(String(128))
    eeg_number: Mapped[str] = mapped_column(String(64), unique=True)
    recorded_at: Mapped[int] = mapped_column(Integer)
    duration_seconds: Mapped[int] = mapped_column(Integer)
    channel_count: Mapped[int] = mapped_column(Integer)
    sample_rate: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(Integer)
    deleted_at: Mapped[int | None] = mapped_column(Integer, nullable=True)

    device_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    device_snapshot: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    @hybrid_property
    def ended_at(self) -> int:
        return self.recorded_at + self.duration_seconds


class RecordFile(Base):
    __tablename__ = "record_files"
    __table_args__ = (
        UniqueConstraint("examination_uid", "kind", "ordinal", name="uq_record_files_kind_ordinal"),
    )
    file_uid: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    examination_uid: Mapped[str] = mapped_column(
        ForeignKey("examinations.examination_uid"), index=True
    )
    file_code: Mapped[str] = mapped_column(String(96), unique=True)
    kind: Mapped[str] = mapped_column(String(16))
    ordinal: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    origin_node_uid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    deleted_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class IntegrationConfiguration(Base):
    __tablename__ = "integration_configuration"
    __table_args__ = (CheckConstraint("id = 1", name="ck_integration_singleton"),)
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))


class IntegrationClient(Base):
    __tablename__ = "integration_clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    # Deprecated compatibility metadata; integration tokens now have global scope.
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_hint: Mapped[str] = mapped_column(String(16))
    generation: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[int] = mapped_column(Integer)
    last_used_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expires_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class IntegrationAudit(Base):
    __tablename__ = "integration_audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(64))
    result: Mapped[str] = mapped_column(String(16))


class EventAudit:
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[int] = mapped_column(Integer)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    updated_at: Mapped[int | None] = mapped_column(Integer)
    deleted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    deleted_at: Mapped[int | None] = mapped_column(Integer)


class EventDefinition(EventAudit, Base):
    __tablename__ = "event_definitions"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_event_version"),
        CheckConstraint("type IN ('preset','custom')", name="ck_event_type"),
        Index("uq_event_active_name", "name", unique=True, sqlite_where=text("deleted_at IS NULL")),
        Index("uq_event_active_code", "code", unique=True, sqlite_where=text("deleted_at IS NULL")),
    )
    event_uid: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    code: Mapped[str] = mapped_column(String(64))
    color: Mapped[str] = mapped_column(String(7))
    type: Mapped[str] = mapped_column(String(8), default="custom")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))


class ExaminationEventMarker(EventAudit, Base):
    __tablename__ = "examination_event_markers"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_marker_version"),
        CheckConstraint("sample_index >= 0", name="ck_marker_sample"),
        Index(
            "uq_marker_active_point",
            "examination_uid",
            "event_uid",
            "sample_index",
            unique=True,
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_marker_active_range",
            "examination_uid",
            "sample_index",
            "marker_uid",
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )
    marker_uid: Mapped[str] = mapped_column(String(36), primary_key=True)
    creation_payload_hash: Mapped[str] = mapped_column(String(64))
    examination_uid: Mapped[str] = mapped_column(
        ForeignKey("examinations.examination_uid", ondelete="RESTRICT")
    )
    event_uid: Mapped[str] = mapped_column(
        ForeignKey("event_definitions.event_uid", ondelete="RESTRICT")
    )
    sample_index: Mapped[int] = mapped_column(Integer)
    event_name_snapshot: Mapped[str] = mapped_column(String(64))
    event_code_snapshot: Mapped[str] = mapped_column(String(64))
    event_color_snapshot: Mapped[str] = mapped_column(String(7))
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class ScreenCalibration(Base):
    __tablename__ = "screen_calibrations"
    __table_args__ = (
        CheckConstraint(
            "horizontal_px_per_mm IS NULL OR "
            "horizontal_px_per_mm BETWEEN (96.0/25.4*0.7) AND (96.0/25.4*4)",
            name="ck_screen_calibration_horizontal",
        ),
        CheckConstraint(
            "vertical_px_per_mm IS NULL OR "
            "vertical_px_per_mm BETWEEN (96.0/25.4*0.7) AND (96.0/25.4*4)",
            name="ck_screen_calibration_vertical",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    context_key: Mapped[str] = mapped_column(Text, unique=True)
    horizontal_px_per_mm: Mapped[float | None] = mapped_column(nullable=True)
    vertical_px_per_mm: Mapped[float | None] = mapped_column(nullable=True)
    updated_at: Mapped[int] = mapped_column(Integer)
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AcquisitionBoxSettings(Base):
    __tablename__ = "acquisition_box_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_acquisition_box_singleton"),
        CheckConstraint(
            "search_port IS NULL OR search_port BETWEEN 1 AND 65535", name="ck_acquisition_box_port"
        ),
        CheckConstraint(
            "(search_ip IS NULL AND search_port IS NULL) OR "
            "(search_ip IS NOT NULL AND search_port IS NOT NULL)",
            name="ck_acquisition_box_search_pair",
        ),
        CheckConstraint(
            "(paired_device_id IS NULL AND paired_at IS NULL) OR "
            "(paired_device_id IS NOT NULL AND paired_at IS NOT NULL)",
            name="ck_acquisition_box_device_pair",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    search_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    search_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paired_device_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="RESTRICT"), nullable=True
    )
    paired_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class BandpassPreset(Base):
    __tablename__ = "bandpass_presets"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 40", name="ck_bandpass_preset_name"),
        CheckConstraint(
            "low_hz >= 0.01 AND high_hz <= 100 AND low_hz < high_hz",
            name="ck_bandpass_preset_frequencies",
        ),
        CheckConstraint("bandpass_order IN (1, 2, 3, 4)", name="ck_bandpass_preset_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)
    low_hz: Mapped[float]
    high_hz: Mapped[float]
    bandpass_order: Mapped[int] = mapped_column(server_default=text("4"))


class MontageScheme(Base):
    __tablename__ = "montage_schemes"
    __table_args__ = (
        CheckConstraint("channel_count IN (8, 16, 32)", name="ck_montage_channel_count"),
        CheckConstraint("version >= 1", name="ck_montage_version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    channel_count: Mapped[int] = mapped_column(Integer)
    reference_mode: Mapped[str] = mapped_column(String(8))
    custom_reference: Mapped[str | None] = mapped_column(String(100))
    electrodes: Mapped[list[str]] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer)
