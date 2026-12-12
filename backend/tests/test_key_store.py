import json
import stat
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from eeg_backend.infrastructure.security.keys import KeyStore, KeyStoreError
from eeg_backend.runtime.settings import Settings


@pytest.fixture
def store(tmp_path):
    if sys.platform == "win32":
        pytest.skip("POSIX development file-store tests")
    return KeyStore(Settings(data_dir=tmp_path / "data"))


def test_create_load_permissions_and_separate_location(store):
    key_id = str(uuid4())
    key = store.create(key_id)
    assert len(key) == 16
    assert store.load(key_id) == key
    path = store.path_for(key_id)
    assert path.parent.name == ".digital-eeg-keys"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert KeyStore(Settings(data_dir=path.parent.parent / "data")).load(key_id) == key


def test_missing_and_duplicate_keys_never_regenerate(store):
    key_id = str(uuid4())
    with pytest.raises(KeyStoreError):
        store.load(key_id)
    key = store.create(key_id)
    with pytest.raises(KeyStoreError):
        store.create(key_id)
    assert store.load(key_id) == key


def test_restore_is_idempotent_but_never_replaces(store):
    key_id = str(uuid4())
    key = b"0123456789abcdef"
    store.store(key_id, key)
    store.store(key_id, key)
    with pytest.raises(KeyStoreError):
        store.store(key_id, b"fedcba9876543210")
    assert store.load(key_id) == key


@pytest.mark.parametrize(
    "key_id", ["../key", "", "A" * 32, str(uuid4()).upper(), str(uuid4()).replace("-", "")]
)
def test_invalid_identifier_has_no_filesystem_side_effect(store, key_id):
    with pytest.raises(KeyStoreError):
        store.create(key_id)
    assert not store.path_for(str(uuid4())).parent.exists()


@pytest.mark.parametrize("key", [b"", b"x" * 15, b"x" * 17, "x" * 16, bytearray(16)])
def test_invalid_restore_key_rejected(store, key):
    with pytest.raises(KeyStoreError):
        store.store(str(uuid4()), key)


def test_corrupt_state_is_not_replaced(store):
    key_id = str(uuid4())
    store.create(key_id)
    path = store.path_for(key_id)
    path.write_text("{broken")
    with pytest.raises(KeyStoreError):
        store.load(key_id)
    with pytest.raises(KeyStoreError):
        store.store(key_id, b"x" * 16)
    assert path.read_text() == "{broken"


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2},
        {"key_id": str(uuid4())},
        {"protection": "dpapi-current-user"},
        {"blob": "invalid base64%="},
        {"blob": "eA=="},
        {"extra": "unexpected"},
    ],
)
def test_invalid_record_rejected(store, change):
    key_id = str(uuid4())
    store.create(key_id)
    path = store.path_for(key_id)
    record = json.loads(path.read_text())
    record.update(change)
    path.write_text(json.dumps(record))
    with pytest.raises(KeyStoreError):
        store.load(key_id)


def test_symlink_key_cannot_be_read_or_replaced(store, tmp_path):
    key_id = str(uuid4())
    store.create(key_id)
    path = store.path_for(key_id)
    target = tmp_path / "target"
    path.rename(target)
    path.symlink_to(target)
    for action in [lambda: store.load(key_id), lambda: store.store(key_id, b"x" * 16)]:
        with pytest.raises(KeyStoreError):
            action()
    assert path.is_symlink()


def test_symlink_directory_rejected(store, tmp_path):
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    store.path_for(str(uuid4())).parent.symlink_to(target, target_is_directory=True)
    with pytest.raises(KeyStoreError):
        store.create(str(uuid4()))
    assert not list(target.iterdir())


def test_world_readable_key_rejected(store):
    key_id = str(uuid4())
    store.create(key_id)
    store.path_for(key_id).chmod(0o644)
    with pytest.raises(KeyStoreError):
        store.load(key_id)


def test_concurrent_create_publishes_exactly_one_complete_key(store):
    key_id = str(uuid4())

    def create():
        try:
            return store.create(key_id)
        except KeyStoreError:
            return None

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: create(), range(8)))
    successful = [key for key in results if key is not None]
    assert len(successful) == 1
    assert store.load(key_id) == successful[0]
    assert len(list(store.path_for(key_id).parent.iterdir())) == 1


def test_world_accessible_directory_rejected(store):
    key_id = str(uuid4())
    store.create(key_id)
    store.path_for(key_id).parent.chmod(0o755)
    with pytest.raises(KeyStoreError):
        store.load(key_id)
    with pytest.raises(KeyStoreError):
        store.create(str(uuid4()))


def test_oversized_and_duplicate_field_records_rejected(store):
    key_id = str(uuid4())
    store.create(key_id)
    path = store.path_for(key_id)
    valid = path.read_text()
    path.write_text(" " * 65537 + valid)
    with pytest.raises(KeyStoreError):
        store.load(key_id)
    path.write_text(valid[:-1] + ', "version": 1}')
    with pytest.raises(KeyStoreError):
        store.load(key_id)


def test_windows_store_uses_profile_location_and_never_falls_back(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from eeg_backend.infrastructure.security import keys

    monkeypatch.setattr(keys, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "profile"))
    calls = []

    def dpapi(data, entropy, *, protect):
        calls.append((entropy, protect))
        if protect:
            return b"protected-ciphertext"
        raise KeyStoreError("different Windows user")

    monkeypatch.setattr(keys, "_dpapi", dpapi)
    windows_store = KeyStore(Settings(data_dir=tmp_path / "data"))
    key_id = str(uuid4())
    key = windows_store.create(key_id)
    path = windows_store.path_for(key_id)
    assert path.parent == tmp_path / "profile" / "Aible" / "DigitalEEG" / "keys"
    assert key not in path.read_bytes()
    assert json.loads(path.read_text())["protection"] == "dpapi-current-user"
    with pytest.raises(KeyStoreError):
        windows_store.load(key_id)
    assert calls == [
        (b"Aible/DigitalEEG/data-key/v1/" + key_id.encode(), True),
        (b"Aible/DigitalEEG/data-key/v1/" + key_id.encode(), False),
    ]


def test_windows_missing_local_appdata_is_error(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from eeg_backend.infrastructure.security import keys

    monkeypatch.setattr(keys, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with pytest.raises(KeyStoreError):
        KeyStore(Settings(data_dir=tmp_path / "data"))


@pytest.mark.parametrize("protect", [True, False])
@pytest.mark.parametrize("success", [True, False])
def test_dpapi_native_boundary_flags_entropy_and_native_cleanup(monkeypatch, protect, success):
    import ctypes
    from types import SimpleNamespace

    from eeg_backend.infrastructure.security import keys

    outputs = []
    released = []
    calls = []

    def operation(source, description, entropy, reserved, prompt, flags, destination):
        incoming = ctypes.cast(source, ctypes.POINTER(keys._DataBlob)).contents
        extra = ctypes.cast(entropy, ctypes.POINTER(keys._DataBlob)).contents
        calls.append(
            (
                ctypes.string_at(incoming.pbData, incoming.cbData),
                ctypes.string_at(extra.pbData, extra.cbData),
                flags,
            )
        )
        assert description is reserved is prompt is None
        buffer = ctypes.create_string_buffer(b"output-value")
        outputs.append(buffer)
        output = ctypes.cast(destination, ctypes.POINTER(keys._DataBlob)).contents
        output.cbData = len(b"output-value")
        output.pbData = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        return int(success)

    def release(pointer):
        released.append(ctypes.string_at(pointer, len(b"output-value")))

    class Function:
        def __init__(self, function):
            self.function = function

        def __call__(self, *args):
            return self.function(*args)

    crypt = SimpleNamespace(
        CryptProtectData=Function(operation), CryptUnprotectData=Function(operation)
    )
    kernel = SimpleNamespace(LocalFree=Function(release))
    monkeypatch.setattr(
        ctypes,
        "WinDLL",
        lambda name, **kwargs: crypt if name == "crypt32.dll" else kernel,
        raising=False,
    )
    if success:
        assert keys._dpapi(b"input", b"app/uuid", protect=protect) == b"output-value"
    else:
        with pytest.raises(KeyStoreError):
            keys._dpapi(b"input", b"app/uuid", protect=protect)
    assert calls == [(b"input", b"app/uuid", 1)]  # UI forbidden; no LOCAL_MACHINE flag.
    assert released == [b"output-value" if protect else b"\x00" * len(b"output-value")]
    assert len(crypt.CryptProtectData.argtypes) == 7
    assert len(crypt.CryptUnprotectData.argtypes) == 7
    assert kernel.LocalFree.restype is ctypes.c_void_p


@pytest.mark.skipif(sys.platform != "win32", reason="Requires actual Windows DPAPI")
def test_actual_windows_dpapi_round_trip_and_entropy_binding(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "profile"))
    store = KeyStore(Settings(data_dir=tmp_path / "data"))
    key_id = str(uuid4())
    key = store.create(key_id)
    assert store.load(key_id) == key
    other_id = str(uuid4())
    record = json.loads(store.path_for(key_id).read_text())
    record["key_id"] = other_id
    store.path_for(other_id).write_text(json.dumps(record))
    with pytest.raises(KeyStoreError):
        store.load(other_id)
