import hashlib
import struct
from unittest.mock import patch

import pytest

from rbmanager.crypto import (
    PythonCryptoBackend,
    create_backend,
    get_backend,
)

KEY = bytes.fromhex(
    "00112233445566778899aabbccddeeff"
)

MAX_COUNTER = (1 << 64) - 1

EXPECTED_KEYSTREAM = bytes.fromhex(
    "aa066658ceca90cbcb958ba45fca36ca"
    "ac1a39ab20082f0dfa24dcc8fab1e75f"
)

EXPECTED_CIPHERTEXT = bytes.fromhex(
    "aa07645bcacf96ccc39c81af53c738c5b"
    "c0b2bb8341d391ae23dc6d3e6acf940"
)


@pytest.fixture
def backend() -> PythonCryptoBackend:
    return PythonCryptoBackend()


def reference_keystream(
    key: bytes,
    first_block: int,
    size: int,
) -> bytes:
    prefix = key[:8] * 2 + key[8:] * 2 + bytes(24)
    output = bytearray()

    for counter in range(
        first_block,
        first_block + (size + 15) // 16,
    ):
        output.extend(
            hashlib.sha1(
                prefix + struct.pack(">Q", counter)
            ).digest()[:16]
        )

    return bytes(output[:size])


def test_backend_name(backend: PythonCryptoBackend) -> None:
    assert backend.name == "python"


def test_backend_is_not_native(
    backend: PythonCryptoBackend,
) -> None:
    assert backend.is_native is False


def test_known_keystream(
    backend: PythonCryptoBackend,
) -> None:
    assert (
        backend.debug_keystream(KEY, 0, 32)
        == EXPECTED_KEYSTREAM
    )


def test_known_ciphertext(
    backend: PythonCryptoBackend,
) -> None:
    assert (
        backend.debug_crypt(KEY, 0, bytes(range(32)))
        == EXPECTED_CIPHERTEXT
    )


@pytest.mark.parametrize(
    "size",
    [
        0,
        1,
        15,
        16,
        17,
        31,
        32,
        33,
        4096,
        262143,
        262144,
        262145,
        524288,
    ],
)
def test_keystream_matches_reference(
    backend: PythonCryptoBackend,
    size: int,
) -> None:
    assert backend.debug_keystream(
        KEY,
        12345,
        size,
    ) == reference_keystream(
        KEY,
        12345,
        size,
    )


@pytest.mark.parametrize(
    "size",
    [0, 1, 15, 16, 17, 4096, 262145],
)
def test_round_trip(
    backend: PythonCryptoBackend,
    size: int,
) -> None:
    plaintext = bytes(
        index % 256 for index in range(size)
    )

    ciphertext = backend.debug_crypt(
        KEY,
        12345,
        plaintext,
    )

    assert backend.debug_crypt(
        KEY,
        12345,
        ciphertext,
    ) == plaintext


def test_invalid_key(
    backend: PythonCryptoBackend,
) -> None:
    with pytest.raises(ValueError):
        backend.debug_keystream(b"invalid", 0, 16)


def test_negative_counter(
    backend: PythonCryptoBackend,
) -> None:
    with pytest.raises(OverflowError):
        backend.debug_keystream(KEY, -1, 16)


def test_negative_size(
    backend: PythonCryptoBackend,
) -> None:
    with pytest.raises(ValueError):
        backend.debug_keystream(KEY, 0, -1)


def test_counter_overflow(
    backend: PythonCryptoBackend,
) -> None:
    with pytest.raises(OverflowError):
        backend.debug_keystream(KEY, MAX_COUNTER, 17)


def test_maximum_counter(
    backend: PythonCryptoBackend,
) -> None:
    assert backend.debug_keystream(
        KEY,
        MAX_COUNTER,
        16,
    ) == reference_keystream(
        KEY,
        MAX_COUNTER,
        16,
    )


def test_explicit_python_selection() -> None:
    backend = create_backend(prefer_native=False)

    assert backend.name == "python"
    assert backend.is_native is False


def test_automatic_python_fallback() -> None:
    with patch(
        "rbmanager.crypto.backend.NativeCryptoBackend",
        side_effect=ImportError("Native extension unavailable"),
    ):
        backend = create_backend()

    assert backend.name == "python"
    assert backend.is_native is False


def test_unexpected_native_error_propagates() -> None:
    with (
        patch(
            "rbmanager.crypto.backend.NativeCryptoBackend",
            side_effect=RuntimeError("Unexpected failure"),
        ),
        pytest.raises(RuntimeError, match="Unexpected failure"),
    ):
        create_backend()


def test_default_backend_is_cached() -> None:
    assert get_backend() is get_backend()
