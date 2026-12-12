"""Read-only storage locations for the administrator's local service page."""

from contextlib import suppress
from pathlib import Path

from fastapi import APIRouter, Request

from eeg_backend.api.account_management import Admin
from eeg_backend.infrastructure.persistence.audit_store import audit_directory
from eeg_backend.infrastructure.security.keys import KeyStore, KeyStoreError

router = APIRouter(prefix="/api/admin/local-service", tags=["local-service"])


@router.get("/file-addresses")
def file_addresses(request: Request, _admin: Admin) -> dict[str, Path]:
    state = request.app.state
    database = Path(state.engine.url.database).resolve()
    data = database.parent
    paths = {
        "data_directory": data,
        "database": database,
        "records": state.acquisition.root,
        "messages": state.admin_messages.path,
        "logs": data / "logs",
        "exports": state.exports.root,
    }
    # The Windows audit and key stores are specific to the service's OS user.
    with suppress(OSError):
        paths["audit"] = audit_directory(state.settings) / "audit.sqlite3"
    with suppress(KeyStoreError):
        paths["keys"] = KeyStore(state.settings).directory
    if state.desktop_runtime_file is not None:
        paths["desktop_state"] = state.desktop_runtime_file
    if state.electron_profile is not None:
        paths["electron_profile"] = state.electron_profile
    return paths
