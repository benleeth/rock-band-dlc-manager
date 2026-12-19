import pytest

from rbmanager.crypto import CryptoBackend, NativeCryptoBackend

pytest.importorskip("rbmanager._native_crypto")


KEY = bytes.fromhex(
    "00112233445566778899aabbccddeeff"
)

EXPECTED_KEYSTREAM = bytes.fromhex(
    "aa066658ceca90cbcb958ba45fca36ca"
    "ac1a39ab20082f0dfa24dcc8fab1e75f"
)

EXPECTED_CIPHERTEXT = bytes.fromhex(
    "aa07645bcacf96ccc39c81af53c738c5b"
    "c0b2bb8341d391ae23dc6d3e6acf940"
)


@pytest.fixture
def backend() -> CryptoBackend:
    return NativeCryptoBackend()


def test_backend_name(backend: CryptoBackend) -> None:
    assert backend.name in {
        "scalar",
        "arm64",
        "avx2",
    }


def test_backend_is_native(backend: CryptoBackend) -> None:
    assert backend.is_native is True


def test_backend_name_stability(
    backend: CryptoBackend,
) -> None:
    expected = backend.name

    for _ in range(1000):
        assert backend.name == expected


def test_known_keystream(backend: CryptoBackend) -> None:
    assert (
        backend.debug_keystream(KEY, 0, 32)
        == EXPECTED_KEYSTREAM
    )


def test_known_ciphertext(backend: CryptoBackend) -> None:
    assert (
        backend.debug_crypt(KEY, 0, bytes(range(32)))
        == EXPECTED_CIPHERTEXT
    )


def test_round_trip(backend: CryptoBackend) -> None:
    plaintext = bytes(range(256))

    ciphertext = backend.debug_crypt(
        KEY,
        12345,
        plaintext,
    )

    assert ciphertext != plaintext

    assert (
        backend.debug_crypt(KEY, 12345, ciphertext)
        == plaintext
    )


def test_empty_keystream(backend: CryptoBackend) -> None:
    assert backend.debug_keystream(KEY, 0, 0) == b""


def test_empty_crypt(backend: CryptoBackend) -> None:
    assert backend.debug_crypt(KEY, 0, b"") == b""


def test_invalid_key(backend: CryptoBackend) -> None:
    with pytest.raises(ValueError):
        backend.debug_keystream(b"invalid", 0, 16)


def test_negative_counter(backend: CryptoBackend) -> None:
    with pytest.raises(OverflowError):
        backend.debug_keystream(KEY, -1, 16)


def test_negative_size(backend: CryptoBackend) -> None:
    with pytest.raises(ValueError):
        backend.debug_keystream(KEY, 0, -1)


def test_counter_overflow(backend: CryptoBackend) -> None:
    with pytest.raises(OverflowError):
        backend.debug_keystream(
            KEY,
            (1 << 64) - 1,
            17,
        )
