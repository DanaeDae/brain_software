"""Exercise the real wheel resource, not a monkeypatched development loader."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

VERIFY_INSTALLED = """
import json
import os
import sys
from pathlib import Path

target, source = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path = [str(target)] + [entry for entry in sys.path if Path(entry).resolve() != source]
import eeg_backend
from eeg_backend.runtime.release import read_release_info, development_manifest
assert Path(eeg_backend.__file__).resolve().is_relative_to(target)
assert development_manifest() is None
print(json.dumps(read_release_info().model_dump(mode='json')))
"""


def test_installed_wheel_reads_real_resource_and_rejects_missing_resource(tmp_path):
    uv = shutil.which("uv")
    assert uv, "The project test workflow requires uv"
    artifacts = tmp_path / "artifacts"
    subprocess.run(
        [uv, "build", str(ROOT / "backend"), "--out-dir", str(artifacts)],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    (wheel,) = artifacts.glob("*.whl")
    target = tmp_path / "installed"
    subprocess.run(
        [
            uv,
            "pip",
            "install",
            "--python",
            sys.executable,
            "--no-deps",
            "--target",
            str(target),
            str(wheel),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    def verify():
        return subprocess.run(
            [sys.executable, "-I", "-c", VERIFY_INSTALLED, str(target), str(ROOT / "backend/src")],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )

    expected = json.loads((ROOT / "release.json").read_text(encoding="utf-8"))
    installed = verify()
    assert installed.returncode == 0, installed.stderr
    # Timestamp serialization may normalize UTC to Z; compare validated JSON values.
    from eeg_backend.runtime.release import ReleaseInfo

    assert json.loads(installed.stdout) == ReleaseInfo.model_validate(expected).model_dump(
        mode="json"
    )

    # Mutation check: the same probe must fail if packaging loses the resource.
    resource = target / "eeg_backend/resources/release.json"
    resource.unlink()
    missing = verify()
    assert missing.returncode != 0
    assert "ReleaseInfoError" in missing.stderr
