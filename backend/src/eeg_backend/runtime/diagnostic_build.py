"""Bind diagnostic line numbers to the exact backend source used for a build."""

import hashlib
import json
import re
import subprocess
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

BUILD_ID = re.compile(r"[0-9a-f]{64}")
GIT_REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def sanitize_build(value):
    if not isinstance(value, dict):
        return None
    build_id, revision = value.get("id"), value.get("git_revision")
    if not isinstance(build_id, str) or not BUILD_ID.fullmatch(build_id):
        return None
    result = {"id": build_id}
    if isinstance(revision, str) and GIT_REVISION.fullmatch(revision):
        result["git_revision"] = revision
    return result


def _revision(root: Path) -> str | None:
    if not (root / ".git").exists():
        return None
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=root,
            text=True, stderr=subprocess.DEVNULL, timeout=2,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return revision if GIT_REVISION.fullmatch(revision) else None


def _archive_directory(root: Path) -> Path:
    return root / ".runtime-tools" / "diagnostic-builds"


def archive_build(root: Path) -> dict[str, str]:
    backend = root / "backend"
    source = backend / "src"
    entries = {
        path.relative_to(source).as_posix(): path.read_bytes()
        for path in sorted((source / "eeg_backend").rglob("*.py"))
        if not path.is_symlink()
    }
    if not entries:
        raise FileNotFoundError("Backend source is unavailable")
    lockfile = backend / "uv.lock"
    if lockfile.is_file() and not lockfile.is_symlink():
        entries["uv.lock"] = lockfile.read_bytes()
    revision = _revision(root)
    digest = hashlib.sha256((revision or "").encode() + b"\0")
    for name, content in entries.items():
        digest.update(name.encode() + b"\0")
        digest.update(hashlib.sha256(content).digest())
    identity = {"id": digest.hexdigest()}
    if revision:
        identity["git_revision"] = revision
    directory = _archive_directory(root)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    archive_path = directory / f"{identity['id']}.zip"
    if not archive_path.exists():
        with NamedTemporaryFile(dir=directory, delete=False) as output:
            temporary = Path(output.name)
        try:
            with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
                for name, content in entries.items():
                    archive.writestr(name, content)
            temporary.replace(archive_path)
        finally:
            temporary.unlink(missing_ok=True)
    return identity


def packaged_build_manifest(root: Path) -> Path:
    identity = archive_build(root)
    directory = _archive_directory(root) / identity["id"]
    directory.mkdir(exist_ok=True, mode=0o700)
    manifest = directory / "build-info.json"
    if not manifest.exists():
        with NamedTemporaryFile(dir=directory, delete=False) as output:
            temporary = Path(output.name)
        try:
            temporary.write_text(json.dumps(identity), encoding="utf-8")
            temporary.replace(manifest)
        finally:
            temporary.unlink(missing_ok=True)
    return manifest


def runtime_build_identity(*, allow_source_archive: bool = True) -> dict[str, str] | None:
    try:
        resource = files("eeg_backend").joinpath("resources/build-info.json")
        if resource.is_file():
            return sanitize_build(json.loads(resource.read_text(encoding="utf-8")))
        package = Path(__file__).resolve().parents[1]
        if (allow_source_archive and package.parent.name == "src"
                and (package.parents[1] / "pyproject.toml").is_file()):
            return archive_build(package.parents[2])
    except (OSError, ValueError):
        return None
    return None
