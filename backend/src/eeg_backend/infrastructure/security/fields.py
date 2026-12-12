"""Authenticated patient data envelopes using the official GmSSL implementation."""

import base64
import binascii
import json
import secrets
from dataclasses import dataclass, field
from functools import cached_property
from uuid import UUID

from eeg_backend.runtime.gmssl import get_gmssl

MAX_PAYLOAD_BYTES = 65536


class FieldEncryptionError(RuntimeError):
    pass


def _decode(value: str) -> bytes:
    try:
        result = base64.b64decode(value, validate=True)
        if base64.b64encode(result).decode("ascii") != value:
            raise ValueError("non-canonical encoding")
        return result
    except (ValueError, binascii.Error) as error:
        raise FieldEncryptionError("患者密文格式无效") from error


def normalize_search(value: str) -> str:
    # SQLite's existing LIKE is case-insensitive for ASCII only.
    return value.translate(
        str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
    )


@dataclass(frozen=True)
class FieldCipher:
    key_id: str
    key: bytes = field(repr=False)

    def __post_init__(self):
        if str(UUID(self.key_id)) != self.key_id or len(self.key) != 16:
            raise ValueError("Invalid patient encryption key")

    def _aad(self, context: bytes) -> bytes:
        return b"aible/patient/sm4-gcm/v1\0" + self.key_id.encode("ascii") + b"\0" + context

    @cached_property
    def _native(self):
        return get_gmssl()

    def encrypt(self, value: dict, context: bytes) -> str:
        data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        if len(data) > MAX_PAYLOAD_BYTES:
            raise FieldEncryptionError("患者数据超出保护范围")
        nonce = secrets.token_bytes(12)
        native = self._native
        operation = native.Sm4Gcm(self.key, nonce, self._aad(context), taglen=16, encrypt=True)
        sealed = operation.update(data) + operation.finish()
        return "$".join(
            (
                "sm4-gcm",
                "v1",
                self.key_id,
                base64.b64encode(nonce).decode("ascii"),
                base64.b64encode(sealed).decode("ascii"),
            )
        )

    def decrypt(self, encoded: str, context: bytes) -> dict:
        if not isinstance(encoded, str) or len(encoded) > 2 * MAX_PAYLOAD_BYTES:
            raise FieldEncryptionError("患者密文格式无效")
        parts = encoded.split("$")
        if len(parts) != 5 or parts[:3] != ["sm4-gcm", "v1", self.key_id]:
            raise FieldEncryptionError("患者密文版本或密钥不匹配")
        nonce, sealed = _decode(parts[3]), _decode(parts[4])
        if len(nonce) != 12 or len(sealed) < 16 or len(sealed) > MAX_PAYLOAD_BYTES + 16:
            raise FieldEncryptionError("患者密文格式无效")
        native = self._native
        try:
            operation = native.Sm4Gcm(self.key, nonce, self._aad(context), taglen=16, encrypt=False)
            # update() can yield unauthenticated bytes: never expose them before finish().
            plaintext = operation.update(sealed) + operation.finish()
            result = json.loads(plaintext)
            if not isinstance(result, dict):
                raise ValueError("invalid payload")
            return result
        except (native.NativeError, ValueError, UnicodeError) as error:
            raise FieldEncryptionError("患者数据认证失败") from error

    def _mac(self, key: bytes, data: bytes) -> str:
        operation = self._native.Sm3Hmac(key)
        operation.update(data)
        return operation.generate_mac().hex()

    def key_check(self) -> str:
        return self._mac(self.key, b"aible/patient/key-check/v1")

    @cached_property
    def _name_key(self) -> bytes:
        return bytes.fromhex(self._mac(self.key, b"aible/patient/name-index-key/v1"))

    def name_digest(self, name: str) -> str:
        return self._mac(self._name_key, b"equals\0" + name.encode())

    def search_token(self, text: str) -> str:
        return self._mac(self._name_key, b"contains\0" + normalize_search(text).encode())

    def name_tokens(self, name: str) -> set[str]:
        if not isinstance(name, str) or len(name) > 64:
            raise FieldEncryptionError("患者姓名超出受支持的检索范围")
        normalized = normalize_search(name)
        return {
            self.search_token(normalized[start:end])
            for start in range(len(normalized))
            for end in range(start + 1, len(normalized) + 1)
        }
