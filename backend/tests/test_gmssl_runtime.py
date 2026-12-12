import hashlib

import pytest


def test_missing_native_library_fails_closed(monkeypatch, tmp_path):
    from eeg_backend.runtime import gmssl

    monkeypatch.setattr(gmssl, "_resource_root", lambda: tmp_path)
    with pytest.raises(gmssl.GmsslUnavailable, match="prepare-gmssl"):
        gmssl.get_gmssl()


def test_official_native_versions_and_pbkdf2():
    from eeg_backend.runtime.gmssl import get_gmssl

    binding = get_gmssl()
    assert binding.GMSSL_PYTHON_VERSION == "2.2.2"
    assert binding.gmssl_library_version_num() == 30200
    assert binding.gmssl_library_version_str() == "GmSSL 3.2.0"
    assert binding.sm3_pbkdf2("密码", b"0123456789abcdef", 10000, 32) == hashlib.pbkdf2_hmac(
        "sm3", "密码".encode(), b"0123456789abcdef", 10000, 32
    )


def test_sm4_gcm_rfc8998_vector_and_tamper_rejection():
    from eeg_backend.runtime.gmssl import get_gmssl

    binding = get_gmssl()
    key = bytes.fromhex("0123456789abcdeffedcba9876543210")
    iv = bytes.fromhex("00001234567800000000abcd")
    aad = bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2")
    plain = bytes.fromhex(
        "aaaaaaaaaaaaaaaabbbbbbbbbbbbbbbbccccccccccccccccdddddddddddddddd"
        "eeeeeeeeeeeeeeeeffffffffffffffffeeeeeeeeeeeeeeeeaaaaaaaaaaaaaaaa"
    )
    expected = bytes.fromhex(
        "17f399f08c67d5ee19d0dc9969c4bb7d5fd46fd3756489069157b282bb200735"
        "d82710ca5c22f0ccfa7cbf93d496ac15a56834cbcf98c397b4024a2691233b8d"
        "83de3541e4c2b58177e065a9bf7b62ec"
    )
    encrypt = binding.Sm4Gcm(key, iv, aad)
    ciphertext = encrypt.update(plain) + encrypt.finish()
    assert ciphertext == expected
    decrypt = binding.Sm4Gcm(key, iv, aad, encrypt=False)
    assert decrypt.update(ciphertext) + decrypt.finish() == plain
    decrypt = binding.Sm4Gcm(key, iv, aad, encrypt=False)
    decrypt.update(ciphertext[:-1] + bytes([ciphertext[-1] ^ 1]))
    with pytest.raises(binding.NativeError):
        decrypt.finish()


def test_rejects_native_corruption_before_loading(monkeypatch, tmp_path):
    import json

    from eeg_backend.runtime import gmssl

    resource = tmp_path / gmssl.platform_id() / gmssl.NATIVE_VERSION
    resource.mkdir(parents=True)
    actual = gmssl.native_library_path()
    (resource / actual.name).write_bytes(b"corrupted")
    (resource / "provenance.json").write_text(json.dumps({"library_sha256": "0" * 64}))
    monkeypatch.setattr(gmssl, "_resource_root", lambda: tmp_path)
    with pytest.raises(gmssl.GmsslUnavailable, match="integrity"):
        gmssl.get_gmssl()


def test_gcm_native_context_preserves_adjacent_memory():
    import ctypes

    from eeg_backend.runtime.gmssl import get_gmssl

    binding = get_gmssl()
    # Exact v3.2.0 headers: SM4_CTR_CTX(168), GHASH_CTX(72), Y/tag/mac/len,
    # followed by uint64_t encedlen. Official 2.2.2 omitted the final 8 bytes.
    assert ctypes.sizeof(binding.Sm4Gcm) == 296

    class GuardedContext(ctypes.Structure):
        _fields_ = [("context", binding.Sm4Gcm), ("guard", ctypes.c_uint64)]

    for _ in range(100):
        guarded = GuardedContext()
        guarded.guard = 0xFEDCBA9876543210
        context = guarded.context
        context.__init__(b"k" * 16, b"i" * 12, b"aad")
        context.update(b"plaintext" * 128)
        context.finish()
        assert guarded.guard == 0xFEDCBA9876543210


def test_rejects_conflicting_gmssl_distribution(monkeypatch, tmp_path):
    from eeg_backend.runtime.gmssl import GmsslUnavailable, get_gmssl

    metadata = tmp_path / "gmssl-3.2.2.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: gmssl\nVersion: 3.2.2\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(GmsslUnavailable, match="Conflicting PyPI gmssl"):
        get_gmssl()


def test_sm3_hmac_matches_independent_hashlib():
    import hmac

    from eeg_backend.runtime.gmssl import get_gmssl

    binding = get_gmssl()
    key = b"key" * 8
    native = binding.Sm3Hmac(key)
    native.update(b"patient identity")
    assert native.generate_mac() == hmac.digest(key, b"patient identity", "sm3")
