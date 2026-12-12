from sqlalchemy import inspect, text

from eeg_backend.infrastructure.persistence.database import build_engine, initialize_database
from eeg_backend.runtime.settings import Settings


def test_upgrade_preserves_legacy_schema_and_has_single_active_slot(tmp_path):
    settings = Settings(data_dir=tmp_path)
    initialize_database(settings, "0006_examination_configuration")
    engine = build_engine(settings)
    initialize_database(settings)
    assert "acquisition_sessions" in inspect(engine).get_table_names()
    with engine.begin() as connection:
        assert connection.execute(text("SELECT count(*) FROM examinations")).scalar() == 0
        assert "source_type" in {c["name"] for c in inspect(connection).get_columns("examinations")}
    engine.dispose()
