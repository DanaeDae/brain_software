import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "prepare_gmssl", Path(__file__).parents[2] / "scripts/prepare-gmssl.py"
)
prepare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare)


def test_offline_cache_requires_exact_sha256(tmp_path):
    archive = tmp_path / "archive.tar.gz"
    archive.write_bytes(b"official archive")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    prepare.verified_download("https://invalid.invalid", archive, digest, offline=True)
    archive.write_bytes(b"altered archive")
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        prepare.verified_download("https://invalid.invalid", archive, digest, offline=True)


@pytest.mark.parametrize("supports_retry_all_errors", [False, True])
def test_verified_download_supports_curl_without_retry_all_errors(
    tmp_path, monkeypatch, supports_retry_all_errors,
):
    archive = tmp_path / "archive.zip"
    payload = b"official archive"
    digest = hashlib.sha256(payload).hexdigest()

    def run_curl(command, *, check, **kwargs):
        has_retry_all_errors = "--retry-all-errors" in command
        if has_retry_all_errors and not supports_retry_all_errors:
            if check:
                raise subprocess.CalledProcessError(2, command)
            return subprocess.CompletedProcess(command, 2)
        if "--version" not in command:
            assert has_retry_all_errors == supports_retry_all_errors
            assert command[command.index("--retry") + 1] == "5"
            Path(command[command.index("--output") + 1]).write_bytes(payload)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(prepare.subprocess, "run", run_curl)
    prepare.verified_download("https://invalid.invalid/archive.zip", archive, digest)
    assert archive.read_bytes() == payload
    assert not archive.with_suffix(".zip.partial").exists()


def test_archive_traversal_is_rejected(tmp_path):
    archive = tmp_path / "unsafe.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        member = tarfile.TarInfo("../libgmssl.so.3.2")
        member.size = 3
        bundle.addfile(member, io.BytesIO(b"bad"))
    with pytest.raises(ValueError, match="Unsafe archive path"):
        prepare.extract_library(archive, "libgmssl.so.3.2", tmp_path / "library")
    assert not (tmp_path / "library").exists()


def test_extracts_only_regular_library(tmp_path):
    archive = tmp_path / "native.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        entries = [("release/lib/libgmssl.so.3.2", b"native"), ("release/bin/tool", b"tool")]
        for name, data in entries:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            bundle.addfile(member, io.BytesIO(data))
    library = tmp_path / "library"
    prepare.extract_library(archive, "libgmssl.so.3.2", library)
    assert library.read_bytes() == b"native"
    assert not (tmp_path / "release").exists()


def test_zip_library_symlink_is_rejected(tmp_path):
    archive = tmp_path / "native.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        member = zipfile.ZipInfo("release/bin/gmssl.dll")
        member.create_system = 3
        member.external_attr = 0o120777 << 16
        bundle.writestr(member, "../../../other.dll")
    with pytest.raises(ValueError, match="must not be an archive symlink"):
        prepare.extract_library(archive, "gmssl.dll", tmp_path / "library")


def test_safe_windows_zip_extracts_library(tmp_path):
    archive = tmp_path / "native.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("release/bin/gmssl.dll", b"native DLL")
        bundle.writestr("release/bin/gmssl.exe", b"unneeded tool")
    library = tmp_path / "library"
    prepare.extract_library(archive, "gmssl.dll", library)
    assert library.read_bytes() == b"native DLL"
    assert not (tmp_path / "release").exists()


def test_prepare_repairs_changed_dll_and_reuses_unchanged_locked_dll(tmp_path, monkeypatch):
    manifest = json.loads(prepare.MANIFEST.read_text())
    platform = "windows-x86_64"
    entry = manifest["platforms"][platform]
    archive = tmp_path / entry["asset"]
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(entry["library"], b"verified DLL")
    entry["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest_path = tmp_path / "gmssl-manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    licenses = tmp_path / "backend/packaging/licenses"
    licenses.mkdir(parents=True)
    for name in ("GmSSL-LICENSE.txt", "gmssl-python-LICENSE.txt"):
        (licenses / name).write_text("test license")
    monkeypatch.setattr(prepare, "ROOT", tmp_path)
    monkeypatch.setattr(prepare, "MANIFEST", manifest_path)
    monkeypatch.setattr(sys, "argv", [
        "prepare-gmssl.py", "--platform", platform, "--cache-dir", str(tmp_path), "--offline",
    ])

    prepare.main()
    library = (tmp_path / "backend/src/eeg_backend/resources/gmssl" / platform
               / manifest["version"] / entry["library"])
    library.write_bytes(b"changed DLL")
    prepare.main()
    assert library.read_bytes() == b"verified DLL"

    replace = Path.replace

    def replace_with_locked_dll(source, target):
        if target == library:
            raise PermissionError("DLL is in use")
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", replace_with_locked_dll)
    prepare.main()
    assert library.read_bytes() == b"verified DLL"
