from collections.abc import Iterator, Mapping
from typing import BinaryIO

from rbmanager.models.package_item import PackageItem
from rbmanager.vendor.pykg import engine


class PayloadReadError(ValueError):
    pass


class PackagePayloadReader:
    MAX_READ_SIZE = 8 * 1024**2
    DEFAULT_CHUNK_SIZE = 1024 * 1024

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
