"""Independent SM4 keys: Windows current-user DPAPI, development POSIX permissions.

The POSIX fallback is explicitly a development convenience: its base64 payload is
plaintext protected only by the OS account's file permissions, not by encryption.
It must never be presented as DPAPI or certified key protection.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import hmac
import json
import os
import secrets
import stat
import sys
import tempfile
from pathlib import Path
from uuid import UUID

from eeg_backend.runtime.settings import Settings


class KeyStoreError(RuntimeError):
    """Key state is absent, inaccessible, invalid, or belongs to another user."""


class _DataBlob(ctypes.Structure):
    # DWORD is always 32-bit, including on Win64.
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, entropy: bytes, *, protect: bool) -> bytes:
    """Use the Windows API without machine scope or interactive prompts.

    https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata
    https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptunprotectdata
    """
    try:
        crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        blob_pointer = ctypes.POINTER(_DataBlob)
        common_args = [
            blob_pointer,
            ctypes.c_void_p,
            blob_pointer,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            blob_pointer,
        ]
        crypt32.CryptProtectData.argtypes = [*common_args[:1], ctypes.c_wchar_p, *common_args[2:]]
        crypt32.CryptProtectData.restype = ctypes.c_int
        crypt32.CryptUnprotectData.argtypes = [
            *common_args[:1],
            ctypes.POINTER(ctypes.c_wchar_p),
            *common_args[2:],
        ]
        crypt32.CryptUnprotectData.restype = ctypes.c_int
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        data_buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        entropy_buffer = (ctypes.c_ubyte * len(entropy)).from_buffer_copy(entropy)
        source = _DataBlob(len(data), data_buffer)
        optional_entropy = _DataBlob(len(entropy), entropy_buffer)
        result = _DataBlob()
        operation = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        try:
            success = operation(
                ctypes.byref(source),
                None,
                ctypes.byref(optional_entropy),
                None,
                None,
                0x01,
                ctypes.byref(result),
            )
            if not success:
                raise KeyStoreError("Windows current-user key protection failed")
            if not result.pbData or not 0 < result.cbData <= 65536:
                raise KeyStoreError("Windows returned an invalid protected key")
            return ctypes.string_at(result.pbData, result.cbData)
        finally:
            if result.pbData:
                # Clear the decrypted native allocation before releasing it.
                if not protect:
                    ctypes.memset(result.pbData, 0, result.cbData)
                kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))
            ctypes.memset(data_buffer, 0, len(data))
    except KeyStoreError:
        raise
    except (OSError, AttributeError, ValueError) as exc:
        raise KeyStoreError("Windows current-user key protection unavailable") from exc


def _unique_record(pairs: list[tuple[str, object]]) -> dict[str, object]:
    record: dict[str, object] = {}
    for name, value in pairs:
        if name in record:
            raise KeyStoreError("Duplicate data key metadata")
        record[name] = value
    return record


class KeyStore:
    """Account-password-independent 128-bit key storage; never regenerate on load."""

    def __init__(self, settings: Settings):
        self._windows = sys.platform == "win32"
        if self._windows:
            local_app_data = os.environ.get("LOCALAPPDATA")
            if not local_app_data or not Path(local_app_data).is_absolute():
                raise KeyStoreError("Windows local application data is unavailable")
            self._root = Path(local_app_data) / "Aible" / "DigitalEEG" / "keys"
        else:
            self._root = settings.data_dir.expanduser().resolve().parent / ".digital-eeg-keys"
        self._protection = "dpapi-current-user" if self._windows else "posix-development-only"

    @property
    def directory(self) -> Path:
        return self._root

    def path_for(self, key_id: str) -> Path:
        try:
            if not isinstance(key_id, str) or str(UUID(key_id)) != key_id:
                raise ValueError
        except (ValueError, AttributeError) as exc:
            raise KeyStoreError("Invalid data key identifier") from exc
        return self._root / f"{key_id}.json"

    def _directory(self, *, create: bool) -> None:
        # Never follow a key directory symlink/junction, including its ancestors.
        for path in reversed((self._root, *self._root.parents)):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise KeyStoreError("Key directory cannot contain symbolic links")
        if create:
            self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self._root.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise KeyStoreError("Invalid key directory")
        if not self._windows:
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise KeyStoreError("Key directory must be private to the OS user")

    def _entropy(self, key_id: str) -> bytes:
        return b"Aible/DigitalEEG/data-key/v1/" + key_id.encode("ascii")

    def create(self, key_id: str) -> bytes:
        self.path_for(key_id)
        key = secrets.token_bytes(16)
        self._write(key_id, key, allow_existing=False)
        return key

    def store(self, key_id: str, key: bytes) -> None:
        """Import a recovered key without replacing any differing existing key."""
        self.path_for(key_id)
        if not isinstance(key, bytes) or len(key) != 16:
            raise KeyStoreError("SM4 data key must contain exactly 16 bytes")
        self._write(key_id, key, allow_existing=True)

    def _write(self, key_id: str, key: bytes, *, allow_existing: bool) -> None:
        path = self.path_for(key_id)
        temporary = None
        try:
            self._directory(create=True)
            protected = _dpapi(key, self._entropy(key_id), protect=True) if self._windows else key
            payload = json.dumps(
                {
                    "version": 1,
                    "key_id": key_id,
                    "protection": self._protection,
                    "blob": base64.b64encode(protected).decode("ascii"),
                }
            ).encode()
            # Fully flush a private temporary file, then publish without overwrite.
            # link() is atomic and fails if another creator has already published.
            fd, temporary = tempfile.mkstemp(prefix=".key-", dir=self._root)
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                if not allow_existing:
                    raise KeyStoreError("Data key already exists") from None
                if not hmac.compare_digest(self.load(key_id), key):
                    raise KeyStoreError("A different data key already exists") from None
        except KeyStoreError:
            raise
        except OSError as exc:
            raise KeyStoreError("Cannot write local data key") from exc
        finally:
            if temporary is not None:
                os.unlink(temporary)

    def load(self, key_id: str) -> bytes:
        path = self.path_for(key_id)
        try:
            self._directory(create=False)
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise KeyStoreError("Key file must be a regular file")
            if not self._windows:
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
                    raise KeyStoreError("Key file must be private to the OS user")
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "rb") as stream:
                actual = os.fstat(stream.fileno())
                if (actual.st_dev, actual.st_ino) != (info.st_dev, info.st_ino):
                    raise KeyStoreError("Key file changed while opening")
                raw = stream.read(65537)
            if len(raw) > 65536:
                raise KeyStoreError("Invalid data key record")
            record = json.loads(raw, object_pairs_hook=_unique_record)
            if (
                not isinstance(record, dict)
                or set(record) != {"version", "key_id", "protection", "blob"}
                or type(record["version"]) is not int
                or record["version"] != 1
                or record["key_id"] != key_id
                or record["protection"] != self._protection
                or not isinstance(record["blob"], str)
            ):
                raise KeyStoreError("Invalid data key record")
            payload = base64.b64decode(record["blob"], validate=True)
            key = (
                _dpapi(payload, self._entropy(key_id), protect=False) if self._windows else payload
            )
            if len(key) != 16:
                raise KeyStoreError("Invalid SM4 data key length")
            return key
        except KeyStoreError:
            raise
        except (OSError, ValueError, TypeError, binascii.Error) as exc:
            raise KeyStoreError("Cannot read local data key; recovery is required") from exc
