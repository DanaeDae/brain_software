"""Portable, password-encrypted recovery of a database's separate patient data key."""

import base64
import hmac
import json
import os
import secrets
import sqlite3
from pathlib import Path

from eeg_backend.infrastructure.security.fields import FieldCipher, FieldEncryptionError
from eeg_backend.infrastructure.security.keys import KeyStore
from eeg_backend.infrastructure.security.passwords import ITERATIONS, MAX_ITERATIONS, MIN_ITERATIONS
from eeg_backend.runtime.gmssl import get_gmssl
from eeg_backend.runtime.settings import Settings


def _state(settings: Settings) -> tuple[str, str]:
    try:
        with sqlite3.connect(f"{settings.database_path.as_uri()}?mode=ro", uri=True) as db:
            row = db.execute(
                "SELECT key_id,key_check FROM patient_encryption_state WHERE id=1"
            ).fetchone()
        if row is None:
            raise FieldEncryptionError("数据库没有患者数据保护信息")
        return row
    except sqlite3.Error as error:
        raise FieldEncryptionError("无法读取待恢复数据库的数据保护信息") from error


def _recovery_cipher(key_id: str, password: str, salt: bytes, iterations: int) -> FieldCipher:
    key = get_gmssl().sm3_pbkdf2(password, salt, iterations, 16)
    return FieldCipher(key_id, key)


def _context(salt: str, iterations: int) -> bytes:
    return f"aible/key-recovery/v1\0{salt}\0{iterations}".encode("ascii")


def export_key_backup(settings: Settings, output: Path, password: str) -> None:
    if not 12 <= len(password) <= 1024:
        raise ValueError("恢复口令须为 12–1024 个字符，请单独妥善保管")
    key_id, check = _state(settings)
    key = KeyStore(settings).load(key_id)
    if not hmac.compare_digest(FieldCipher(key_id, key).key_check(), check):
        raise FieldEncryptionError("患者数据密钥不匹配")
    salt = secrets.token_bytes(16)
    encoded_salt = base64.b64encode(salt).decode("ascii")
    sealed = _recovery_cipher(key_id, password, salt, ITERATIONS).encrypt(
        {"key": base64.b64encode(key).decode("ascii")},
        _context(encoded_salt, ITERATIONS),
    )
    data = json.dumps(
        {
            "format": "aible-patient-key-v1",
            "key_id": key_id,
            "salt": encoded_salt,
            "iterations": ITERATIONS,
            "sealed": sealed,
        },
        separators=(",", ":"),
    ).encode()
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def import_key_backup(settings: Settings, source: Path, password: str) -> str:
    key_id, check = _state(settings)
    try:
        if source.is_symlink() or source.stat().st_size > 16384 or len(password) > 1024:
            raise ValueError("invalid recovery data")
        record = json.loads(source.read_bytes())
        if (
            not isinstance(record, dict)
            or set(record) != {"format", "key_id", "salt", "iterations", "sealed"}
            or record["format"] != "aible-patient-key-v1"
            or record["key_id"] != key_id
            or type(record["iterations"]) is not int
            or not MIN_ITERATIONS <= record["iterations"] <= MAX_ITERATIONS
            or not isinstance(record["salt"], str)
        ):
            raise ValueError("invalid recovery data")
        salt = base64.b64decode(record["salt"], validate=True)
        if len(salt) != 16 or base64.b64encode(salt).decode("ascii") != record["salt"]:
            raise ValueError("invalid salt")
        cipher = _recovery_cipher(key_id, password, salt, record["iterations"])
        payload = cipher.decrypt(record["sealed"], _context(record["salt"], record["iterations"]))
        if set(payload) != {"key"} or not isinstance(payload["key"], str):
            raise ValueError("invalid key")
        key = base64.b64decode(payload["key"], validate=True)
        if not hmac.compare_digest(FieldCipher(key_id, key).key_check(), check):
            raise ValueError("wrong key")
    except (ValueError, TypeError, KeyError, OSError) as error:
        raise FieldEncryptionError("恢复包无效、口令错误或与数据库不匹配") from error
    KeyStore(settings).store(key_id, key)
    return key_id
