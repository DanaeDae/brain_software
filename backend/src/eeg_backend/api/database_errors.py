import logging
import sqlite3

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, SQLAlchemyError, TimeoutError

from eeg_backend.infrastructure.persistence.database import sqlite_error_code

logger = logging.getLogger(__name__)

DATABASE_UNAVAILABLE = (503, "database_unavailable", "数据库暂不可用，请联系管理员")
DATABASE_BUSY = (503, "database_busy", "数据库正忙，请稍后重试")
DATABASE_ERROR = (500, "database_error", "数据处理失败，请联系管理员")
SQLITE_ERRORS = {
    sqlite3.SQLITE_BUSY: DATABASE_BUSY,
    sqlite3.SQLITE_LOCKED: DATABASE_BUSY,
    sqlite3.SQLITE_CANTOPEN: DATABASE_UNAVAILABLE,
    sqlite3.SQLITE_FULL: (507, "database_storage_full", "存储空间不足，请联系管理员"),
}


def classify_database_error(error: SQLAlchemyError) -> tuple[int, str, str]:
    if isinstance(error, TimeoutError):
        return 503, "database_timeout", "数据库连接等待超时，请稍后重试"

    code = sqlite_error_code(error)
    # Extended SQLite codes carry the primary code in the least significant byte.
    if code is not None and (response := SQLITE_ERRORS.get(code & 0xFF)) is not None:
        return response
    if isinstance(error, DBAPIError) and error.connection_invalidated:
        return DATABASE_UNAVAILABLE
    return DATABASE_ERROR


async def database_error_response(_request: Request, error: SQLAlchemyError) -> JSONResponse:
    status, code, detail = classify_database_error(error)
    logger.warning("Database request failed: %s (%s)", code, type(error).__name__)
    return JSONResponse({"detail": detail, "code": code}, status_code=status)
