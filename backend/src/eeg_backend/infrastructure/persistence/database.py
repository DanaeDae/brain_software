import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine, event, inspect, text
from sqlalchemy.exc import DBAPIError

from eeg_backend.runtime.settings import Settings


def sqlite_error_code(error: Exception) -> int | None:
    if isinstance(error, DBAPIError) and isinstance(error.orig, sqlite3.Error):
        return getattr(error.orig, "sqlite_errorcode", None)
    return None


def is_sqlite_unique_violation(error: Exception) -> bool:
    return sqlite_error_code(error) in (
        sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, sqlite3.SQLITE_CONSTRAINT_UNIQUE,
    )


def build_engine(settings: Settings) -> Engine:
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite", database=str(settings.database_path)),
        connect_args={"check_same_thread": False, "timeout": 5},
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA secure_delete=ON")
        _record.info["eeg_settings"] = settings

    return engine


def initialize_database(settings: Settings, revision: str = "head") -> None:
    config = Config()
    migrations = Path(__file__).resolve().with_name("migrations")
    config.set_main_option("script_location", str(migrations).replace("%", "%%"))
    database_existed = settings.database_path.exists()
    engine = build_engine(settings)
    try:
        with engine.begin() as connection:
            # pysqlite legacy mode otherwise commits early DDL before the first DML.
            # An actual SQLite transaction makes provisioning/migration failures retryable.
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            config.attributes["connection"] = connection
            config.attributes["fresh_database"] = (
                not database_existed and not inspect(connection).get_table_names()
            )
            command.upgrade(config, revision)
        _finish_patient_protection(engine)
    finally:
        engine.dispose()


def _finish_patient_protection(engine: Engine) -> None:
    with engine.connect() as connection:
        if not inspect(connection).has_table("patient_encryption_state"):
            return
        required = connection.scalar(
            text("SELECT cleanup_complete FROM patient_encryption_state WHERE id=1")
        )
        from eeg_backend.infrastructure.security.patient_data import connection_cipher

        # Check the owning OS user's key on every startup, including databases
        # whose migration cleanup is already complete. Recovery commands bypass
        # initialization so an authorized recovery remains possible without it.
        connection_cipher(connection)
        if required != 0:
            return
        connection.commit()
        # secure_delete protects future writes; VACUUM removes historical plaintext
        # in already-freed pages. Keep the pending marker until all cleanup succeeds,
        # so interrupted/blocked maintenance is retried before the service starts.
        connection.exec_driver_sql("VACUUM")
        checkpoint = connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)").first()
        if checkpoint is not None and checkpoint[0] != 0:
            raise RuntimeError("患者数据清理被其他数据库连接阻塞，请停止相关程序后重试")
        connection.execute(
            text("UPDATE patient_encryption_state SET cleanup_complete=1 WHERE id=1")
        )
        connection.commit()
