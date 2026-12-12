import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

backend = Path(SPECPATH).parent
root = backend.parent
datas = collect_data_files("eeg_backend", include_py_files=True)
# Always ship the current release manifest, independent of launch directory.
datas = [(source, dest) for source, dest in datas if Path(source).name != "release.json"]
manifest = os.environ.get("EEG_RELEASE_MANIFEST_PATH", str(root / "release.json"))
datas.append((manifest, "eeg_backend/resources"))
# Fail packaging before producing an application missing the offline crypto runtime.
import sys
sys.path.insert(0, str(backend / "src"))
from eeg_backend.runtime.diagnostic_build import packaged_build_manifest
from eeg_backend.runtime.gmssl import get_gmssl, native_library_path
build_manifest = packaged_build_manifest(root)
datas.append((str(build_manifest), "eeg_backend/resources"))
get_gmssl()
gmssl_library = native_library_path()
gmssl_destination = "eeg_backend/resources/gmssl/" + "/".join(gmssl_library.parts[-3:-1])
# Native libraries belong in binaries, not collect_data_files' ordinary data category.
datas = [(source, dest) for source, dest in datas
         if Path(source) != gmssl_library
         and ("gmssl" not in Path(source).parts or gmssl_library.parent in Path(source).parents)]
datas += copy_metadata("gmssl-python")
brainflow_binaries = [
    (source, dest) for source, dest in collect_dynamic_libs("brainflow")
    if Path(source).stem in {"DataHandler", "DataHandler32", "libDataHandler"}
]
# MNE uses lazy-loader stubs for filtering, epochs and its public analysis APIs.
datas += collect_data_files("mne", includes=["*.pyi", "**/*.pyi"])
datas += copy_metadata("mne")
datas += copy_metadata("autoreject")
datas += collect_data_files("reportlab")
datas += collect_data_files("docx")
datas += collect_data_files("esptool")
datas += copy_metadata("esptool")

a = Analysis(
    [str(backend / "packaging/entrypoint.py")],
    pathex=[str(backend / "src")],
    binaries=(brainflow_binaries + collect_dynamic_libs("pyedflib")
              + [(str(gmssl_library), gmssl_destination)]),
    datas=datas,
    hiddenimports=(["gmssl", "mne.time_frequency.psd", "mne.utils.progressbar",
                    "mne.io.array._array", "mne.epochs", "mne._fiff.meas_info",
                    "mne.filter", "autoreject"]
                   + collect_submodules("eeg_backend") + collect_submodules("uvicorn")
                   + collect_submodules("websockets")
                   + collect_submodules("pyedflib")),
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "ruff", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="eeg-backend",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="backend")
if packaged_build_manifest(root) != build_manifest:
    raise RuntimeError("打包过程中后端源码发生变化，请重新构建以匹配诊断构建身份。")

# PyInstaller may rewrite load paths and ad-hoc sign Mach-O binaries. Hash the final
# artifact, retaining the verified upstream archive hash in its provenance record.
import hashlib
import json

packaged_gmssl = Path(coll.name) / "_internal" / gmssl_destination
provenance_path = packaged_gmssl / "provenance.json"
provenance = json.loads(provenance_path.read_text())
provenance["library_sha256"] = hashlib.sha256(
    (packaged_gmssl / gmssl_library.name).read_bytes()
).hexdigest()
provenance["packaged_by"] = "PyInstaller"
provenance_path.write_text(json.dumps(provenance, indent=2) + "\n")
