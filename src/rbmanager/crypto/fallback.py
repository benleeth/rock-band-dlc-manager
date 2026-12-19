import hashlib
import struct
import sys

from Cryptodome.Util.strxor import strxor

BLOCK_SIZE = 16
KEY_SIZE = 16
MAX_COUNTER = (1 << 64) - 1
KEYSTREAM_BATCH_SIZE = 256 * 1024


class PythonCryptoBackend:
    """Portable Python implementation of PS3 debug cryptography."""

    @property
    def name(self) -> str:
        return "python"

    @property
    def is_native(self) -> bool:
        return False

    @staticmethod
    def _validate(
        key: bytes,
        first_block: int,
        size: int,
    ) -> None:
        if not isinstance(key, bytes):
            raise TypeError("key must be bytes")

        if len(key) != KEY_SIZE:
            raise ValueError(
                "key must contain exactly 16 bytes"
            )

        if not isinstance(first_block, int) or isinstance(
            first_block, bool
        ):
            raise TypeError(
                "first_block must be an integer"
            )

        if not 0 <= first_block <= MAX_COUNTER:
            raise OverflowError(
                "first_block exceeds uint64 range"
            )

        if not isinstance(size, int) or isinstance(size, bool):
            raise TypeError("size must be an integer")

        if not -sys.maxsize - 1 <= size <= sys.maxsize:
            raise OverflowError(
                "size exceeds platform integer range"
            )

        if size < 0:
            raise ValueError("size must not be negative")

        block_count = (size + BLOCK_SIZE - 1) // BLOCK_SIZE

        if (
            block_count
            and block_count - 1 > MAX_COUNTER - first_block
        ):
            raise OverflowError(
                "cryptographic counter range exceeds uint64"
            )

    @staticmethod
    def _generate_keystream(
        key: bytes,
        first_block: int,
        size: int,
    ) -> bytes:
        if size == 0:
            return b""

        prefix = (
            key[:8] * 2
            + key[8:] * 2
            + bytes(24)
        )

        block_count = (size + BLOCK_SIZE - 1) // BLOCK_SIZE
        batch_blocks = KEYSTREAM_BATCH_SIZE // BLOCK_SIZE

        sha1 = hashlib.sha1
        pack = struct.pack

        if block_count <= batch_blocks:
            blocks = [
                sha1(prefix + pack(">Q", counter)).digest()[:16]
                for counter in range(
                    first_block,
                    first_block + block_count,
                )
            ]

            return b"".join(blocks)[:size]

        output = bytearray(block_count * BLOCK_SIZE)

        for batch_start in range(
            0,
            block_count,
            batch_blocks,
        ):
            batch_count = min(
                batch_blocks,
                block_count - batch_start,
            )

            counter_start = first_block + batch_start

            blocks = [
                sha1(prefix + pack(">Q", counter)).digest()[:16]
                for counter in range(
                    counter_start,
                    counter_start + batch_count,
                )
            ]

            start = batch_start * BLOCK_SIZE
            end = start + batch_count * BLOCK_SIZE

            output[start:end] = b"".join(blocks)

            del blocks

        return bytes(output)[:size]

    def debug_keystream(
        self,
        key: bytes,
        first_block: int,
        size: int,
    ) -> bytes:
        self._validate(key, first_block, size)

        return self._generate_keystream(
            key,
            first_block,
            size,
        )

    def debug_crypt(
        self,
        key: bytes,
        first_block: int,
        data: bytes,
    ) -> bytes:
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")

        self._validate(key, first_block, len(data))

        if not data:
            return b""

        keystream = self._generate_keystream(
            key,
            first_block,
            len(data),
        )

        return strxor(data, keystream)
