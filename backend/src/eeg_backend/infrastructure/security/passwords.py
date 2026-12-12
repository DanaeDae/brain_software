"""Versioned PBKDF2-HMAC-SM3 records; Argon2id is verification-only."""

import hmac
import re
import secrets

from pwdlib import PasswordHash

# Benchmark the supported GmSSL native build before changing this cost.
ITERATIONS = 300_000
MIN_ITERATIONS = 10_000
MAX_ITERATIONS = 1_000_000
_RECORD = re.compile(r"\$pbkdf2-sm3\$v=1\$i=([1-9][0-9]{3,6})\$([0-9a-f]{32})\$([0-9a-f]{64})")
_LEGACY = re.compile(
    r"\$argon2id\$v=19\$m=([1-9][0-9]{0,5}),t=([1-9][0-9]?),p=([1-9][0-9]?)"
    r"\$[A-Za-z0-9+/]{11,86}\$[A-Za-z0-9+/]{22,86}"
)


def _derive(password: str, salt: bytes, iterations: int) -> bytes:
    # Import lazily: importing authentication must not initialize native libraries.
    from eeg_backend.runtime.gmssl import get_gmssl

    return get_gmssl().sm3_pbkdf2(password, salt, iterations, 32)


class PasswordService:
    def __init__(self) -> None:
        self._legacy = PasswordHash.recommended()

    def hash(self, password: str) -> str:
        salt = secrets.token_bytes(16)
        digest = _derive(password, salt, ITERATIONS)
        return f"$pbkdf2-sm3$v=1$i={ITERATIONS}${salt.hex()}${digest.hex()}"

    def needs_upgrade(self, hashed: str) -> bool:
        return hashed.startswith("$argon2id$")

    def verify(self, password: str, hashed: str) -> bool:
        if not isinstance(hashed, str) or len(hashed) > 255:
            return False
        match = _RECORD.fullmatch(hashed)
        if match:
            iterations = int(match[1])
            if not MIN_ITERATIONS <= iterations <= MAX_ITERATIONS:
                return False
            digest = _derive(password, bytes.fromhex(match[2]), iterations)
            return hmac.compare_digest(digest, bytes.fromhex(match[3]))
        legacy = _LEGACY.fullmatch(hashed)
        if legacy:
            # Bound untrusted resource parameters before invoking the legacy verifier.
            memory, cost, parallelism = map(int, legacy.groups())
            if 8 * parallelism <= memory <= 262_144 and cost <= 10 and parallelism <= 16:
                return self._legacy.verify(password, hashed)
        return False
