from unittest.mock import Mock, patch

from rbmanager.crypto import PythonCryptoBackend
from rbmanager.vendor.pykg.engine import (
    PKG_RELEASE_TYPE_DEBUG,
    crypt_stream,
    debug_digest_blocks,
    debug_keystream,
    get_debug_keystream_block,
)

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")

DEBUG_HEADER = {
    "release_type": PKG_RELEASE_TYPE_DEBUG,
    "qa_digest": KEY,
}

RETAIL_HEADER = {
    "release_type": 0x8000,
    "iv": KEY,
}


def test_debug_keystream_uses_backend():
    backend = Mock()
    backend.debug_keystream.return_value = b"\xaa" * 32

    with patch(
        "rbmanager.vendor.pykg.engine.get_backend",
        return_value=backend,
    ):
        result = debug_keystream(KEY, 12345, 32)

    assert result == b"\xaa" * 32

    backend.debug_keystream.assert_called_once_with(
        KEY,
        12345,
        32,
    )


def test_debug_keystream_block_uses_backend():
    backend = Mock()
    backend.debug_keystream.return_value = b"\xaa" * 16

    with patch(
        "rbmanager.vendor.pykg.engine.get_backend",
        return_value=backend,
    ):
        result = get_debug_keystream_block(KEY, 255)

    assert result == b"\xaa" * 16

    backend.debug_keystream.assert_called_once_with(
        KEY,
        255,
        16,
    )


def test_debug_crypt_stream_uses_fused_backend():
    backend = Mock()
    backend.debug_crypt.return_value = b"\xaa" * 32

    data = bytes(range(32))

    with patch(
        "rbmanager.vendor.pykg.engine.get_backend",
        return_value=backend,
    ):
        result = crypt_stream(
            DEBUG_HEADER,
            data,
            4096,
        )

    assert result == b"\xaa" * 32

    backend.debug_crypt.assert_called_once_with(
        KEY,
        256,
        data,
    )

    backend.debug_keystream.assert_not_called()


def test_retail_crypt_stream_does_not_use_backend():
    with patch(
        "rbmanager.vendor.pykg.engine.get_backend",
    ) as get_backend:
        result = crypt_stream(
            RETAIL_HEADER,
            bytes(range(32)),
            0,
        )

    assert len(result) == 32

    get_backend.assert_not_called()


def test_empty_crypt_stream_does_not_use_backend():
    with patch(
        "rbmanager.vendor.pykg.engine.get_backend",
    ) as get_backend:
        result = crypt_stream(
            DEBUG_HEADER,
            b"",
            0,
        )

    assert result == b""

    get_backend.assert_not_called()


def test_debug_digest_blocks_use_backend():
    backend = Mock(wraps=PythonCryptoBackend())

    with patch(
        "rbmanager.vendor.pykg.engine.get_backend",
        return_value=backend,
    ):
        header_digest, metadata_digest = debug_digest_blocks(
            bytes(range(128)),
            bytes(range(64)),
        )

    assert len(header_digest) == 64
    assert len(metadata_digest) == 64

    assert backend.debug_keystream.call_count == 2

    backend.debug_crypt.assert_not_called()


def test_debug_crypt_stream_with_python_fallback():
    backend = PythonCryptoBackend()
    data = bytes(range(32))

    expected = bytes.fromhex(
        "aa07645bcacf96ccc39c81af53c738c5b"
        "c0b2bb8341d391ae23dc6d3e6acf940"
    )

    with patch(
        "rbmanager.vendor.pykg.engine.get_backend",
        return_value=backend,
    ):
        encrypted = crypt_stream(
            DEBUG_HEADER,
            data,
            0,
        )

        decrypted = crypt_stream(
            DEBUG_HEADER,
            encrypted,
            0,
        )

    assert encrypted == expected
    assert decrypted == data
