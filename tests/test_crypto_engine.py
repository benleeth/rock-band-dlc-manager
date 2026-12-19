import hashlib
import struct

import pytest
from Cryptodome.Cipher import AES

from rbmanager.vendor.pykg.engine import (
    PKG_RELEASE_TYPE_DEBUG,
    PS3_NPDRM_KEY,
    crypt_stream,
    debug_digest_blocks,
    debug_keystream,
    get_debug_keystream_block,
)

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")

BLOCK_VECTORS = (
    (0, "aa066658ceca90cbcb958ba45fca36ca"),
    (1, "ac1a39ab20082f0dfa24dcc8fab1e75f"),
    (255, "e9be114778dd8bc61321098409fb60e5"),
    (256, "399fb9194e7308f6a9e926a463acd887"),
    (2**32 - 1, "eb7fd3ce7b9cf0c922e7cfaf4ace75a8"),
    (2**32, "b08cde7ffe312c299de505cdfcd562a7"),
    (2**64 - 1, "a51a7ab16b72434fb47d1317f23fb956"),
)

EXPECTED_KEYSTREAM = bytes.fromhex(
    "aa066658ceca90cbcb958ba45fca36caac1a39ab20082f0dfa24dcc8fab1e75f"
)

PLAINTEXT = bytes(range(32))

CIPHERTEXT = bytes.fromhex("aa07645bcacf96ccc39c81af53c738c5bc0b2bb8341d391ae23dc6d3e6acf940")

DEBUG_HEADER = {
    "release_type": PKG_RELEASE_TYPE_DEBUG,
    "qa_digest": KEY,
}

RETAIL_HEADER = {
    "release_type": 0x8000,
    "iv": KEY,
}


def reference_keystream(
    key: bytes,
    first_block: int,
    size: int,
) -> bytes:
    prefix = key[:8] * 2 + key[8:] * 2 + bytes(24)

    blocks = (
        hashlib.sha1(prefix + struct.pack(">Q", counter)).digest()[:16]
        for counter in range(
            first_block,
            first_block + (size + 15) // 16,
        )
    )

    return b"".join(blocks)[:size]


@pytest.mark.parametrize(
    ("counter", "expected"),
    BLOCK_VECTORS,
)
def test_debug_keystream_fixed_vector(
    counter,
    expected,
):
    assert debug_keystream(
        KEY,
        counter,
        16,
    ) == bytes.fromhex(expected)


@pytest.mark.parametrize(
    ("counter", "expected"),
    BLOCK_VECTORS,
)
def test_debug_keystream_block_fixed_vector(
    counter,
    expected,
):
    assert get_debug_keystream_block(
        KEY,
        counter,
    ) == bytes.fromhex(expected)


@pytest.mark.parametrize("size", range(33))
def test_debug_keystream_partial_blocks(size):
    assert (
        debug_keystream(
            KEY,
            0,
            size,
        )
        == EXPECTED_KEYSTREAM[:size]
    )


@pytest.mark.parametrize(
    "key",
    (
        bytes(16),
        bytes([255]) * 16,
        bytes(range(16)),
        KEY,
    ),
)
@pytest.mark.parametrize(
    "counter",
    (
        0,
        1,
        65535,
        65536,
        2**32,
    ),
)
@pytest.mark.parametrize(
    "size",
    (
        1,
        16,
        17,
        1024,
        4097,
    ),
)
def test_debug_keystream_matches_reference(
    key,
    counter,
    size,
):
    assert debug_keystream(
        key,
        counter,
        size,
    ) == reference_keystream(
        key,
        counter,
        size,
    )


@pytest.mark.parametrize(
    "size",
    (
        256 * 1024 - 1,
        256 * 1024,
        256 * 1024 + 1,
        512 * 1024,
        512 * 1024 + 17,
    ),
)
def test_debug_keystream_batch_boundaries(size):
    assert debug_keystream(
        KEY,
        12345,
        size,
    ) == reference_keystream(
        KEY,
        12345,
        size,
    )


@pytest.mark.parametrize(
    "split",
    (
        16,
        32,
        64,
        1024,
        4096,
        65536,
        256 * 1024,
    ),
)
def test_debug_keystream_chunk_independence(split):
    size = 512 * 1024 + 16
    first_block = 12345

    complete = debug_keystream(
        KEY,
        first_block,
        size,
    )

    first = debug_keystream(
        KEY,
        first_block,
        split,
    )

    second = debug_keystream(
        KEY,
        first_block + split // 16,
        size - split,
    )

    assert first + second == complete


def test_debug_keystream_empty():
    assert debug_keystream(KEY, 0, 0) == b""


def test_debug_keystream_maximum_counter():
    assert debug_keystream(
        KEY,
        2**64 - 1,
        16,
    ) == bytes.fromhex("a51a7ab16b72434fb47d1317f23fb956")


def test_debug_keystream_counter_overflow():
    with pytest.raises(OverflowError):
        debug_keystream(
            KEY,
            2**64 - 1,
            17,
        )


def test_debug_keystream_negative_counter():
    with pytest.raises(OverflowError):
        debug_keystream(KEY, -1, 16)


def test_debug_crypt_stream_fixed_encryption():
    assert (
        crypt_stream(
            DEBUG_HEADER,
            PLAINTEXT,
            0,
        )
        == CIPHERTEXT
    )


def test_debug_crypt_stream_fixed_decryption():
    assert (
        crypt_stream(
            DEBUG_HEADER,
            CIPHERTEXT,
            0,
        )
        == PLAINTEXT
    )


def test_debug_crypt_stream_nonzero_offset():
    assert (
        crypt_stream(
            DEBUG_HEADER,
            PLAINTEXT[16:],
            16,
        )
        == CIPHERTEXT[16:]
    )


def test_debug_crypt_stream_preserves_leading_zeros():
    assert crypt_stream(
        DEBUG_HEADER,
        EXPECTED_KEYSTREAM,
        0,
    ) == bytes(32)


@pytest.mark.parametrize(
    "size",
    (
        16,
        32,
        1024,
        65536,
        256 * 1024,
        512 * 1024,
    ),
)
def test_debug_crypt_stream_round_trip(size):
    data = bytes(range(256)) * ((size + 255) // 256)

    data = data[:size]

    encrypted = crypt_stream(
        DEBUG_HEADER,
        data,
        4096,
    )

    decrypted = crypt_stream(
        DEBUG_HEADER,
        encrypted,
        4096,
    )

    assert decrypted == data
    assert len(encrypted) == len(data)


@pytest.mark.parametrize(
    "split",
    (
        16,
        1024,
        65536,
        256 * 1024,
    ),
)
def test_debug_crypt_stream_chunk_independence(split):
    data = bytes(range(256)) * 2048
    stream_pos = 4096

    complete = crypt_stream(
        DEBUG_HEADER,
        data,
        stream_pos,
    )

    first = crypt_stream(
        DEBUG_HEADER,
        data[:split],
        stream_pos,
    )

    second = crypt_stream(
        DEBUG_HEADER,
        data[split:],
        stream_pos + split,
    )

    assert first + second == complete


@pytest.mark.parametrize(
    "header",
    (
        DEBUG_HEADER,
        RETAIL_HEADER,
    ),
)
def test_crypt_stream_empty(header):
    assert crypt_stream(header, b"", 0) == b""


@pytest.mark.parametrize(
    "header",
    (
        DEBUG_HEADER,
        RETAIL_HEADER,
    ),
)
@pytest.mark.parametrize(
    "position",
    (
        1,
        15,
        17,
        31,
    ),
)
def test_crypt_stream_rejects_unaligned_position(
    header,
    position,
):
    with pytest.raises(
        ValueError,
        match="16-byte aligned",
    ):
        crypt_stream(
            header,
            bytes(16),
            position,
        )


@pytest.mark.parametrize(
    "header",
    (
        DEBUG_HEADER,
        RETAIL_HEADER,
    ),
)
@pytest.mark.parametrize(
    "size",
    (
        1,
        15,
        17,
        31,
    ),
)
def test_crypt_stream_rejects_unaligned_length(
    header,
    size,
):
    with pytest.raises(
        ValueError,
        match="16-byte aligned",
    ):
        crypt_stream(
            header,
            bytes(size),
            0,
        )


@pytest.mark.parametrize(
    "position",
    (
        0,
        16,
        4096,
        65536,
    ),
)
def test_retail_crypt_stream_matches_reference(position):
    data = bytes(range(256))

    counter = (int.from_bytes(KEY, "big") + position // 16) % (2**128)

    cipher = AES.new(
        PS3_NPDRM_KEY,
        AES.MODE_CTR,
        nonce=b"",
        initial_value=counter,
    )

    expected = cipher.encrypt(data)

    assert (
        crypt_stream(
            RETAIL_HEADER,
            data,
            position,
        )
        == expected
    )


def test_retail_crypt_stream_round_trip():
    data = bytes(range(256)) * 16

    encrypted = crypt_stream(
        RETAIL_HEADER,
        data,
        4096,
    )

    assert (
        crypt_stream(
            RETAIL_HEADER,
            encrypted,
            4096,
        )
        == data
    )


def test_retail_crypt_stream_counter_wraparound():
    header = {
        "release_type": 0x8000,
        "iv": bytes([255]) * 16,
    }

    data = bytes(range(32))

    cipher = AES.new(
        PS3_NPDRM_KEY,
        AES.MODE_CTR,
        nonce=b"",
        initial_value=0,
    )

    assert crypt_stream(
        header,
        data,
        16,
    ) == cipher.encrypt(data)


def test_debug_digest_blocks_match_reference():
    header = bytes(range(128))
    metadata = bytes(range(64))

    header_sha = hashlib.sha1(header).digest()[3:19]

    metadata_sha = hashlib.sha1(metadata).digest()[3:19]

    metadata_pad = reference_keystream(
        metadata_sha,
        0,
        48,
    )

    header_pad = reference_keystream(
        header_sha,
        0,
        48,
    )

    expected_header = header_sha + bytes(
        a ^ b
        for a, b in zip(
            metadata_pad,
            header_pad,
            strict=True,
        )
    )

    expected_metadata = metadata_sha + metadata_pad

    actual_header, actual_metadata = debug_digest_blocks(header, metadata)

    assert actual_header == expected_header
    assert actual_metadata == expected_metadata

    assert len(actual_header) == 64
    assert len(actual_metadata) == 64
