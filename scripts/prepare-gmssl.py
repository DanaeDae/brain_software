#!/usr/bin/env python3
"""Prepare hash-pinned official GmSSL binaries; runtime never downloads anything."""

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "backend/packaging/gmssl-manifest.json"


def host_platform():
    system = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}[platform.system()]
    machine = platform.machine().lower()
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x86_64"
    return f"{system}-{arch}"


def verified_download(url, destination, expected, offline=False):
    if destination.is_file() and hashlib.sha256(destination.read_bytes()).hexdigest() == expected:
        return
    if offline:
        raise ValueError(f"Offline archive missing or SHA256 mismatch: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".partial")
    try:
        command = ["curl", "--fail", "--location", "--retry", "5"]
        # Some build machines ship curl versions older than --retry-all-errors.
        retry_support = subprocess.run(
            ["curl", "--retry-all-errors", "--version"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        if retry_support.returncode == 0:
            command.append("--retry-all-errors")
        command.extend([
            "--connect-timeout", "20", "--max-time", "600", "--output", str(partial), url,
        ])
        subprocess.run(command, check=True)
        actual = hashlib.sha256(partial.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"SHA256 mismatch for {url}: {actual}")
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)


def extract_library(archive, library, destination):
    """Extract one regular library only; reject traversal and never follow archive links."""
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            entries = [(item.filename, item) for item in bundle.infolist()]
            matches = []
            for name, item in entries:
                validate_member(name)
                if PurePosixPath(name).name == library and not item.is_dir():
                    # Unix symlink encoded in ZIP external attributes.
                    if (item.external_attr >> 16) & 0o170000 == 0o120000:
                        raise ValueError("Native library must not be an archive symlink")
                    matches.append(item)
            if len(matches) != 1:
                raise ValueError(f"Expected one {library}, found {len(matches)}")
            with bundle.open(matches[0]) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target)
    else:
        with tarfile.open(archive, "r:gz") as bundle:
            members = bundle.getmembers()
            for item in members:
                validate_member(item.name)
            matches = [item for item in members if PurePosixPath(item.name).name == library
                       and item.isfile()]
            if len(matches) != 1:
                raise ValueError(f"Expected one regular {library}, found {len(matches)}")
            with bundle.extractfile(matches[0]) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target)


def validate_member(name):
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or (path.parts and ":" in path.parts[0]):
        raise ValueError(f"Unsafe archive path: {name}")


def main():
    manifest = json.loads(MANIFEST.read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=list(manifest["platforms"]), default=host_platform())
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".runtime-tools/gmssl/downloads")
    parser.add_argument(
        "--offline", action="store_true", help="Use only previously verified archives",
    )
    args = parser.parse_args()
    entry = manifest["platforms"][args.platform]
    archive = args.cache_dir / entry["asset"]
    verified_download(manifest["base_url"] + entry["asset"], archive, entry["sha256"], args.offline)
    destination = (ROOT / "backend/src/eeg_backend/resources/gmssl" / args.platform
                   / manifest["version"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        prepared = Path(temporary)
        library = prepared / entry["library"]
        extract_library(archive, entry["library"], library)
        shutil.copyfile(ROOT / "backend/packaging/licenses/GmSSL-LICENSE.txt",
                        prepared / "GmSSL-LICENSE.txt")
        shutil.copyfile(ROOT / "backend/packaging/licenses/gmssl-python-LICENSE.txt",
                        prepared / "gmssl-python-LICENSE.txt")
        (prepared / "provenance.json").write_text(json.dumps({
            "version": manifest["version"], "binding_version": manifest["binding_version"],
            "binding_commit": manifest["binding_commit"],
            "asset": entry["asset"], "archive_sha256": entry["sha256"],
            "library_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        }, indent=2) + "\n")
        destination.mkdir(exist_ok=True)
        for item in prepared.iterdir():
            target = destination / item.name
            # Windows can lock a loaded DLL against replacement even when it has the same bytes.
            if (target.is_file() and not target.is_symlink()
                    and target.read_bytes() == item.read_bytes()):
                continue
            item.replace(target)
    print(f"Prepared GmSSL {manifest['version']}: {destination}")


if __name__ == "__main__":
    main()
