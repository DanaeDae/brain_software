"""Embed validated source release metadata in wheels and source distributions."""

import json
import runpy
import sys
import tomllib
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        # An isolated build has not installed the package yet.
        sys.path.insert(0, str(root / "src"))
        try:
            model = runpy.run_path(str(root / "src/eeg_backend/runtime/release.py"))["ReleaseInfo"]
        finally:
            sys.path.pop(0)
        source = root.parent / "release.json"
        if not source.is_file():
            source = root / "release.json"  # A self-contained source distribution.
        raw = source.read_text(encoding="utf-8")
        info = model.model_validate_json(raw)
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        if project["project"]["version"] != info.components.backend.version:
            raise ValueError("Python 包版本与 release.json 不一致")
        if (root.parent / "package.json").is_file():
            for path, expected in [
                (root.parent / "package.json", info.product_version),
                (root.parent / "frontend/package.json", info.components.frontend.version),
            ]:
                if json.loads(path.read_text(encoding="utf-8"))["version"] != expected:
                    raise ValueError(f"{path.name} 版本与 release.json 不一致")
        target = root / "src/eeg_backend/resources/release.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(raw, encoding="utf-8")
        if self.target_name == "sdist":
            build_data["force_include"][str(source)] = "release.json"
