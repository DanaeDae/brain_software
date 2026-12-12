"""Isolated real backend for browser tests; never touches the user's demo data."""

import time
from contextlib import asynccontextmanager
from tempfile import TemporaryDirectory
from uuid import uuid4

import uvicorn
from eeg_backend.api.auth import Database, require_user
from eeg_backend.application.auth import PASSWORD_HASH, create_user
from eeg_backend.application.bootstrap_accounts import initialize_accounts
from eeg_backend.application.examination_configuration import (
    create_configured_examination,
    freeze_configuration,
    save_device,
)
from eeg_backend.application.patients import create_patient
from eeg_backend.application.system_controls import SystemControls, UnsupportedControls
from eeg_backend.domain.examination_configuration import (
    DeviceInfo,
    DeviceInput,
    ExaminationIndexInput,
)
from eeg_backend.domain.patients import PatientInput
from eeg_backend.infrastructure.persistence.database import (
    build_engine,
    initialize_database,
)
from eeg_backend.infrastructure.persistence.models import Examination, User
from eeg_backend.main import create_app
from eeg_backend.runtime.diagnostics import DiagnosticWriter
from eeg_backend.runtime.release import read_release_info
from eeg_backend.runtime.settings import Settings
from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from backend.tests.capture_fixture import install_capture_fixture, pair_capture_fixture
from backend.tests.playback_fixture import seed_playback_examinations


def add_capture_fixture(app: FastAPI):
    app_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def fixture_lifespan(instance: FastAPI):
        async with app_lifespan(instance):
            install_capture_fixture(instance.state.acquisition)
            yield

    app.router.lifespan_context = fixture_lifespan

    @app.post("/api/test-fixtures/paired-ab32", dependencies=[Depends(require_user)])
    def pair_ab32(db: Database) -> DeviceInfo:
        device = pair_capture_fixture(db)
        info = DeviceInfo.model_validate(device)
        db.commit()
        return info


def main():
    with TemporaryDirectory(prefix="eeg-e2e-") as directory:
        settings = Settings(
            data_dir=directory, allowed_origins=["http://127.0.0.1:5174"]
        )
        initialize_database(settings)
        initialize_accounts(settings)
        create_user(settings, "demo", "Demo123456")
        create_user(settings, "second", "Other123456")
        # Seed a separate playback patient before the legacy and live-acquisition fixtures.
        seed_playback_examinations(settings, "demo")
        # This fixture exists only in the temporary browser-test database.
        engine = build_engine(settings)
        with Session(engine) as db:
            admin = db.get(User, 1)
            admin.password_hash = PASSWORD_HASH.hash("Admin123456")
            admin.must_change_password = False
            patient = create_patient(
                db,
                PatientInput(
                    name="记录管理测试", birth_date="1995-01-01", sex="female"
                ),
            )
            root = settings.data_dir / "records"
            root.mkdir(exist_ok=True)
            (root / "test-eeg.edf").write_bytes(b"TEST-EEG-ONLY")
            db.add(
                Examination(
                    patient_id=patient.id,
                    device_name="PONY",
                    eeg_number="123",
                    recorded_at=int(time.time()),
                    duration_seconds=90,
                    channel_count=32,
                    sample_rate=1000,
                    filename="test-eeg.edf",
                    storage_key="test-eeg.edf",
                    size_bytes=13,
                )
            )
            db.commit()
        with Session(engine) as db:
            snapshot_patient = create_patient(
                db,
                PatientInput(name="配置快照测试", birth_date="1990-01-01", sex="male"),
            )
            device = save_device(
                db,
                DeviceInput(
                    name="快照测试设备",
                    device_type="Pony",
                    ip_address="127.0.0.2",
                    channel_count=32,
                    default_sample_rate=500,
                ),
            )
            frozen = freeze_configuration(db, snapshot_patient.id, device.id, 16, 250)
            create_configured_examination(
                db,
                frozen,
                ExaminationIndexInput(
                    eeg_number="CONFIG-HISTORY-1",
                    recorded_at=int(time.time()),
                    duration_seconds=90,
                    filename="test-eeg.edf",
                    storage_key="test-eeg.edf",
                    size_bytes=13,
                ),
            )
        engine.dispose()
        diagnostics = DiagnosticWriter(
            settings.database_path.parent / "logs", uuid4().hex, read_release_info().product_version
        )
        try:
            diagnostics.record("backend_ready")
            app = create_app(settings, diagnostic_writer=diagnostics)
            add_capture_fixture(app)
            # Browser tests must never read or change the host's physical audio/display devices.
            # Tests of supported controls intercept the hardware HTTP boundary explicitly.
            app.state.system_controls = SystemControls(
                UnsupportedControls("自动化测试不访问物理系统设备")
            )
            uvicorn.run(app, host="127.0.0.1", port=8001, log_level="warning")
        finally:
            diagnostics.close()


if __name__ == "__main__":
    main()
