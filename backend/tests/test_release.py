import importlib
import json

import pytest
from pydantic import ValidationError


def manifest():
    return {
        "product_version": "1.2.3",
        "released_at": None,
        "components": {
            "frontend": {"version": "0.2.0"},
            "backend": {"version": "0.3.0"},
            "desktop": {"version": None},
        },
    }


def release_module():
    return importlib.import_module("eeg_backend.runtime.release")


def test_release_accepts_independent_components_and_timezone():
    module = release_module()
    info = module.ReleaseInfo.model_validate(manifest())
    assert info.product_version == "1.2.3"
    assert info.components.desktop.version is None
    assert info.released_at is None
    payload = manifest() | {"released_at": "2026-10-16T10:00:00+08:00"}
    assert (
        module.ReleaseInfo.model_validate(payload).released_at.utcoffset().total_seconds() == 28800
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("product_version", "01.2.3"),
        ("product_version", "1.2"),
        ("released_at", "2026-10-16"),
        ("released_at", "2026-02-31T00:00:00Z"),
        ("released_at", "2026-10-16T10:00:00"),
        ("released_at", 123),
    ],
)
def test_release_rejects_invalid_versions_and_dates(field, value):
    with pytest.raises(ValidationError):
        release_module().ReleaseInfo.model_validate(manifest() | {field: value})


def test_release_rejects_missing_nonnullable_component():
    payload = manifest()
    payload["components"]["frontend"]["version"] = None
    with pytest.raises(ValidationError):
        release_module().ReleaseInfo.model_validate(payload)


def test_release_exposes_update_history_and_accepts_older_manifests():
    model = release_module().ReleaseInfo
    assert model.model_validate(manifest()).update_history == []
    entry = {
        "version": "1.2.2",
        "released_at": "2026-10-16T02:30:00Z",
        "changes": ["显示装机时间"],
    }
    info = model.model_validate(manifest() | {"update_history": [entry]})
    assert info.model_dump(mode="json")["update_history"] == [entry]


def test_release_reads_packaged_resource_without_source_cwd(tmp_path, monkeypatch):
    module = release_module()
    resource = tmp_path / "release.json"
    resource.write_text(json.dumps(manifest() | {"product_spec": "NS-M0802"}), encoding="utf-8")
    monkeypatch.setattr(module, "development_manifest", lambda: None)
    monkeypatch.setattr(module, "packaged_manifest", lambda: resource)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EEG_PRODUCT_SPEC", "NS-M3201")
    assert module.read_release_info().product_version == "1.2.3"
    assert module.read_release_info().product_spec == "NS-M0802"
    resource.write_text("broken", encoding="utf-8")
    with pytest.raises(module.ReleaseInfoError):
        module.read_release_info()
    resource.unlink()
    with pytest.raises(module.ReleaseInfoError):
        module.read_release_info()


def test_malformed_release_does_not_prevent_app_creation(monkeypatch):
    module = release_module()
    from eeg_backend.main import create_app

    def broken():
        raise module.ReleaseInfoError("bad resource")

    monkeypatch.setattr(module, "read_release_info", broken)
    assert create_app() is not None


def test_app_api_version_follows_backend_release_component(monkeypatch):
    module = release_module()
    from eeg_backend.main import create_app

    monkeypatch.setattr(
        module, "read_release_info", lambda: module.ReleaseInfo.model_validate(manifest())
    )
    assert create_app().version == "0.3.0"
