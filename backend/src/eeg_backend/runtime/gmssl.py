"""Load the pinned official binding against our private, offline GmSSL runtime."""

import ctypes.util
import hashlib
import importlib
import importlib.metadata
import json
import platform
import threading
from pathlib import Path
from types import ModuleType

NATIVE_VERSION = "3.2.0"
BINDING_VERSION = "2.2.2"
BINDING_COMMIT = "ca69e8caa1c5e536e377b4b8d92c783fd3739472"
BINDING_URL = f"https://github.com/GmSSL/GmSSL-Python/archive/{BINDING_COMMIT}.tar.gz"
_LOCK = threading.RLock()


class GmsslUnavailable(RuntimeError):
    """The verified, packaged GmSSL runtime is unavailable or incompatible."""


def platform_id() -> str:
    system = platform.system()
    machine = platform.machine().lower()
    if system == "Windows" and machine in {"amd64", "x86_64"}:
        return "windows-x86_64"
    if system == "Darwin" and machine in {"arm64", "aarch64"}:
        return "macos-arm64"
    if system == "Darwin" and machine in {"amd64", "x86_64"}:
        return "macos-x86_64"
    if system == "Linux" and machine in {"amd64", "x86_64"}:
        return "linux-x86_64"
    raise GmsslUnavailable(f"Unsupported GmSSL platform: {system}/{machine}")


def _resource_root() -> Path:
    return Path(__file__).resolve().parent.parent / "resources" / "gmssl"


def native_library_path() -> Path:
    target = platform_id()
    filename = ("gmssl.dll" if target.startswith("windows") else
                "libgmssl.3.2.dylib" if target.startswith("macos") else "libgmssl.so.3.2")
    path = _resource_root() / target / NATIVE_VERSION / filename
    if not path.is_file():
        raise GmsslUnavailable(
            "GmSSL native runtime missing; run python scripts/prepare-gmssl.py before use/build"
        )
    try:
        provenance = json.loads((path.parent / "provenance.json").read_text())
        if hashlib.sha256(path.read_bytes()).hexdigest() != provenance["library_sha256"]:
            raise ValueError("native digest mismatch")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise GmsslUnavailable(
            "GmSSL native runtime integrity check failed; run prepare-gmssl"
        ) from exc
    return path


def get_gmssl() -> ModuleType:
    """Return the pinned official Python revision with our private GmSSL 3.2.0.

    Upstream has no explicit library-path option. During its initial import, redirect only
    find_library('gmssl') to our absolute path, then immediately restore the resolver.
    libc/msvcrt resolution is unchanged. Subsequent calls validate the loaded handle too.
    """
    with _LOCK:
        path = native_library_path()
        try:
            try:
                importlib.metadata.distribution("gmssl")
            except importlib.metadata.PackageNotFoundError:
                pass
            else:
                raise GmsslUnavailable("Conflicting PyPI gmssl package; install only gmssl-python")
            if importlib.metadata.version("gmssl-python") != BINDING_VERSION:
                raise GmsslUnavailable(f"gmssl-python {BINDING_VERSION} is required")
            distribution = importlib.metadata.distribution("gmssl-python")
            provenance = json.loads(distribution.read_text("direct_url.json") or "{}")
            if provenance.get("url") != BINDING_URL:
                raise GmsslUnavailable(
                    "Pinned official GmSSL-Python revision is required; run uv sync"
                )
            resolver = ctypes.util.find_library
            try:
                ctypes.util.find_library = (
                    lambda name: str(path) if name == "gmssl" else resolver(name)
                )
                binding = importlib.import_module("gmssl")
            finally:
                ctypes.util.find_library = resolver
            if Path(binding.gmssl._name).resolve() != path.resolve():
                raise GmsslUnavailable("A different GmSSL library was already loaded")
            if (binding.GMSSL_PYTHON_VERSION != BINDING_VERSION
                    or binding.gmssl_library_version_num() != 30200
                    or binding.gmssl_library_version_str() != "GmSSL 3.2.0"):
                raise GmsslUnavailable("GmSSL binding/native ABI version mismatch")
            if ctypes.sizeof(binding.Sm4Gcm) != 296:
                raise GmsslUnavailable("Official binding SM4-GCM ABI mismatch")
            return binding
        except GmsslUnavailable:
            raise
        except (ImportError, OSError, ValueError, AttributeError) as exc:
            # A failed import is removed by Python, allowing preparation followed by retry.
            raise GmsslUnavailable("Cannot load pinned GmSSL runtime") from exc
