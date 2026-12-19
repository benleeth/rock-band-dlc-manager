import random
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from rbmanager.crypto import (
    NativeCryptoBackend,
    PythonCryptoBackend,
)

pytest.importorskip("rbmanager._native_crypto")

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
MAX_COUNTER = (1 << 64) - 1

SIZES = [
    0,
    1,
    15,
    16,
    17,
    31,
    32,
    33,
    127,
    128,
    129,
    4096,
    65536,
    262143,
    262144,
    262145,
    524288,
    1048576,
]

COUNTERS = [
    0,
    1,
    255,
    256,
    12345,
    (1 << 32) - 1,
    1 << 32,
    (1 << 63) - 1,
    1 << 63,
]


@pytest.fixture(scope="module")
def native() -> NativeCryptoBackend:
    return NativeCryptoBackend()


@pytest.fixture(scope="module")
def fallback() -> PythonCryptoBackend:
    return PythonCryptoBackend()


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("counter", COUNTERS)
def test_keystream_equivalence(
    native,
    fallback,
    size,
    counter,
):
    assert native.debug_keystream(
        KEY, counter, size
    ) == fallback.debug_keystream(
        KEY, counter, size
    )


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("counter", COUNTERS)
def test_crypt_equivalence(
    native,
    fallback,
    size,
    counter,
):
    data = bytes(range(256)) * ((size + 255) // 256)
    data = data[:size]

    encrypted = native.debug_crypt(KEY, counter, data)

    assert encrypted == fallback.debug_crypt(
        KEY, counter, data
    )

    assert native.debug_crypt(
        KEY, counter, encrypted
    ) == data


@pytest.mark.parametrize("size", [0, 1, 15, 16])
def test_maximum_counter(native, fallback, size):
    data = b"\xaa" * size

    assert native.debug_keystream(
        KEY, MAX_COUNTER, size
    ) == fallback.debug_keystream(
        KEY, MAX_COUNTER, size
    )

    assert native.debug_crypt(
        KEY, MAX_COUNTER, data
    ) == fallback.debug_crypt(
        KEY, MAX_COUNTER, data
    )


@pytest.mark.parametrize(
    "key, counter, size, exception",
    [
        (b"", 0, 16, ValueError),
        (b"\x00" * 15, 0, 16, ValueError),
        (b"\x00" * 17, 0, 16, ValueError),
        (bytearray(KEY), 0, 16, TypeError),
        (memoryview(KEY), 0, 16, TypeError),
        ("invalid", 0, 16, TypeError),
        (None, 0, 16, TypeError),
        (KEY, -1, 16, OverflowError),
        (KEY, 1 << 64, 16, OverflowError),
        (KEY, True, 16, TypeError),
        (KEY, 1.5, 16, TypeError),
        (KEY, "0", 16, TypeError),
        (KEY, 0, -1, ValueError),
        (KEY, 0, True, TypeError),
        (KEY, 0, 1.5, TypeError),
        (KEY, 0, "16", TypeError),
        (KEY, 0, sys.maxsize + 1, OverflowError),
        (KEY, MAX_COUNTER, 17, OverflowError),
        (KEY, MAX_COUNTER - 1, 33, OverflowError),
    ],
)
def test_keystream_exception_parity(
    native,
    fallback,
    key,
    counter,
    size,
    exception,
):
    for backend in (native, fallback):
        with pytest.raises(exception):
            backend.debug_keystream(key, counter, size)


@pytest.mark.parametrize(
    "key, counter, data, exception",
    [
        (b"", 0, b"", ValueError),
        (bytearray(KEY), 0, b"", TypeError),
        (KEY, -1, b"", OverflowError),
        (KEY, 1 << 64, b"", OverflowError),
        (KEY, True, b"", TypeError),
        (KEY, 1.5, b"", TypeError),
        (KEY, 0, bytearray(16), TypeError),
        (KEY, 0, memoryview(b"\x00" * 16), TypeError),
        (KEY, 0, "invalid", TypeError),
        (KEY, 0, None, TypeError),
        (KEY, MAX_COUNTER, b"\x00" * 17, OverflowError),
    ],
)
def test_crypt_exception_parity(
    native,
    fallback,
    key,
    counter,
    data,
    exception,
):
    for backend in (native, fallback):
        with pytest.raises(exception):
            backend.debug_crypt(key, counter, data)


def test_randomized_equivalence(native, fallback):
    rng = random.Random(2026)

    for _ in range(256):
        key = rng.randbytes(16)
        counter = rng.randrange(1 << 63)
        size = rng.randrange(8193)
        data = rng.randbytes(size)

        assert native.debug_keystream(
            key, counter, size
        ) == fallback.debug_keystream(
            key, counter, size
        )

        assert native.debug_crypt(
            key, counter, data
        ) == fallback.debug_crypt(
            key, counter, data
        )


@pytest.mark.parametrize(
    "chunk_size",
    [16, 128, 4096, 65536, 262144],
)
def test_chunk_independence(native, chunk_size):
    data = bytes(range(256)) * 4096
    first_block = 12345

    expected = native.debug_crypt(
        KEY, first_block, data
    )

    chunks = []

    for offset in range(0, len(data), chunk_size):
        chunks.append(
            native.debug_crypt(
                KEY,
                first_block + offset // 16,
                data[offset:offset + chunk_size],
            )
        )

    assert b"".join(chunks) == expected


@pytest.mark.parametrize("workers", [1, 2, 4, 8, 16])
def test_concurrent_native_execution(
    native,
    fallback,
    workers,
):
    rng = random.Random(2026)

    jobs = [
        (
            rng.randbytes(16),
            rng.randrange(1 << 63),
            rng.randbytes(262144),
        )
        for _ in range(32)
    ]

    expected = [
        fallback.debug_crypt(key, counter, data)
        for key, counter, data in jobs
    ]

    backend_name = native.name

    def process(job):
        key, counter, data = job

        assert native.name == backend_name

        encrypted = native.debug_crypt(
            key, counter, data
        )

        assert native.debug_crypt(
            key, counter, encrypted
        ) == data

        return encrypted

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:
        results = list(executor.map(process, jobs))

    assert results == expected
