import json
from zipfile import ZipFile

from eeg_backend.runtime import diagnostic_build


def test_build_identity_archives_exact_backend_sources(tmp_path):
    root = tmp_path / "checkout"
    worker = root / "backend/src/eeg_backend/acquisition/worker.py"
    worker.parent.mkdir(parents=True)
    worker.write_bytes(b"first source\n")
    (root / "backend/src/eeg_backend/secret.txt").write_bytes(b"not backend code")
    lockfile = root / "backend/uv.lock"
    lockfile.write_bytes(b"dependency versions")

    first = diagnostic_build.archive_build(root)
    assert diagnostic_build.archive_build(root) == first
    sources = root / ".runtime-tools/diagnostic-builds"
    with ZipFile(sources / f"{first['id']}.zip") as archive:
        assert archive.namelist() == ["eeg_backend/acquisition/worker.py", "uv.lock"]
        assert archive.read("eeg_backend/acquisition/worker.py") == b"first source\n"
    worker.write_bytes(b"second source\n")
    second = diagnostic_build.archive_build(root)
    assert second["id"] != first["id"]
    metadata = diagnostic_build.packaged_build_manifest(root)
    assert json.loads(metadata.read_text()) == second
    assert (sources / f"{first['id']}.zip").exists()
