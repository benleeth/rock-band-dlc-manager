from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Event
from typing import BinaryIO

from rbmanager.crypto import get_backend
from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.models.package_item import PackageItem
from rbmanager.services.bounded_executor import BoundedExecutor
from rbmanager.services.worker_allocator import WorkerAllocator
from rbmanager.vendor.pykg import engine


class PayloadReadError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class _EncryptedChunk:
    block_start: int
    prefix_size: int
    data: bytes


class PackagePayloadReader:
    MAX_READ_SIZE = 8 * 1024**2
    DEFAULT_CHUNK_SIZE = 256 * 1024

    def read(
        self,
        stream: BinaryIO,
        header: Mapping,
        item: PackageItem,
        *,
        offset: int = 0,
        size: int | None = None,
    ) -> bytes:
        if not item.is_file:
            raise PayloadReadError("Cannot read a non-file package item.")

        if item.data_offset < 0 or item.data_size < 0:
            raise PayloadReadError("Invalid item data region.")

        if offset < 0 or offset > item.data_size:
            raise PayloadReadError("Read offset is outside the file payload.")

        remaining = item.data_size - offset

        if size is None:
            size = remaining

        if size < 0:
            raise PayloadReadError("Read size cannot be negative.")

        if size > remaining:
            raise PayloadReadError("Read exceeds the file payload boundary.")

        if size > self.MAX_READ_SIZE:
            raise PayloadReadError("Read exceeds the maximum permitted size.")

        if item.data_offset + item.data_size > header["data_size"]:
            raise PayloadReadError("File payload exceeds the package data region.")

        if size == 0:
            return b""

        data = engine.decrypt_region(
            stream,
            header,
            item.data_offset + offset,
            size,
        )

        if len(data) != size:
            raise PayloadReadError("Decrypted payload is incomplete.")

        return data

    def read_prefix(
        self,
        stream: BinaryIO,
        header: Mapping,
        item: PackageItem,
        size: int,
    ) -> bytes:
        return self.read(
            stream,
            header,
            item,
            size=min(size, item.data_size),
        )

    def iter_chunks(
        self,
        stream: BinaryIO,
        header: Mapping,
        item: PackageItem,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> Iterator[bytes]:
        if not item.is_file:
            raise PayloadReadError("Cannot stream a non-file package item.")

        if not 0 < chunk_size <= self.MAX_READ_SIZE:
            raise PayloadReadError("Invalid payload chunk size.")

        # Validate the complete payload region before yielding data.
        self.read(
            stream,
            header,
            item,
            offset=0,
            size=0,
        )

        offset = 0

        while offset < item.data_size:
            size = min(
                chunk_size,
                item.data_size - offset,
            )

            chunk = self.read(
                stream,
                header,
                item,
                offset=offset,
                size=size,
            )

            yield chunk

            offset += len(chunk)

    @contextmanager
    def parallel_chunks(
        self,
        stream: BinaryIO,
        header: Mapping,
        item: PackageItem,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        mode: ExecutionMode = ExecutionMode.AUTO,
        memory_budget: int = WorkerAllocator.DEFAULT_MEMORY_BUDGET,
        cancel_event: Event | None = None,
    ) -> Iterator[Iterator[bytes]]:
        """Read on the consuming thread and decrypt independent chunks in order.

        The caller owns the stream and must not access it concurrently.
        Consume results inside the context; exiting waits for running workers.
        Retail packages and the Python debug backend use one worker.
        The allocator bounds queued crypto payloads, not total process memory.
        """
        if type(chunk_size) is not int or not 0 < chunk_size <= self.MAX_READ_SIZE:
            raise PayloadReadError("Invalid payload chunk size.")

        # Snapshot metadata and validate the complete item before reading.
        header = dict(header)
        self.read(stream, header, item, offset=0, size=0)

        debug = header["release_type"] == engine.PKG_RELEASE_TYPE_DEBUG
        backend = get_backend() if debug and item.data_size else None

        # Bound the maximum encrypted buffer, including an alignment prefix
        # and (for retail AES) any padding needed by crypt_stream.
        if chunk_size % 16 == 0:
            max_prefix = item.data_offset % 16
        else:
            max_prefix = 15

        buffer_size = min(chunk_size, item.data_size) + max_prefix
        buffer_size = max(1, engine.align16(buffer_size))

        allocator = WorkerAllocator()
        allocation = allocator.allocate(
            mode=mode,
            is_native=backend is not None and backend.is_native,
            task_count=(item.data_size + chunk_size - 1) // chunk_size,
            chunk_size=buffer_size,
            memory_budget=memory_budget,
        )

        def encrypted_chunks() -> Iterator[_EncryptedChunk]:
            for offset in range(0, item.data_size, chunk_size):
                size = min(chunk_size, item.data_size - offset)
                position = item.data_offset + offset
                block_start = position & ~15
                prefix_size = position - block_start
                read_size = prefix_size + size

                stream.seek(header["data_offset"] + block_start)
                data = stream.read(read_size)

                if len(data) != read_size:
                    raise PayloadReadError("Encrypted payload is incomplete.")

                yield _EncryptedChunk(block_start, prefix_size, data)
                del data

        def decrypt(chunk: _EncryptedChunk) -> bytes:
            if backend is not None:
                # Debug crypt supports arbitrary output lengths. Pin the
                # selected backend for the entire operation.
                plain = backend.debug_crypt(
                    header["qa_digest"],
                    chunk.block_start // 16,
                    chunk.data,
                )
            else:
                # Retail AES-CTR uses the existing aligned engine interface.
                padded = engine.align16(len(chunk.data))
                plain = engine.crypt_stream(
                    header,
                    chunk.data + bytes(padded - len(chunk.data)),
                    chunk.block_start,
                )

            expected_size = len(chunk.data)
            if backend is None:
                expected_size = engine.align16(expected_size)

            if len(plain) != expected_size:
                raise PayloadReadError("Decrypted payload is incomplete.")

            return plain[chunk.prefix_size : len(chunk.data)]

        executor = BoundedExecutor(allocation)
        with executor.map_ordered(
            decrypt, encrypted_chunks(), cancel_event=cancel_event
        ) as results:
            yield results
