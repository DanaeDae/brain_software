from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_packaging_collects_pyedflib_extension():
    spec = (ROOT / "backend/packaging/eeg-backend.spec").read_text(encoding="utf-8")
    assert 'collect_submodules("pyedflib")' in spec
    assert 'collect_dynamic_libs("pyedflib")' in spec
    entry = (ROOT / "backend/packaging/entrypoint.py").read_text(encoding="utf-8")
    assert "freeze_support" in entry


def test_smoke_refuses_existing_directory(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("smoke_export", ROOT / "scripts/smoke_export.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(FileExistsError):
        module.smoke(tmp_path / "absent.exe", tmp_path)


def test_smoke_rejects_non_test_source_before_starting_service(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("smoke_export", ROOT / "scripts/smoke_export.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    destination = tmp_path / "new-data"
    with pytest.raises(ValueError, match="source-record"):
        module.smoke(tmp_path / "absent.exe", destination, tmp_path / "formal-record")
    assert not destination.exists()
