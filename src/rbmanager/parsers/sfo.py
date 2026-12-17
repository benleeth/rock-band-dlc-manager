import re
import struct
from types import MappingProxyType

from rbmanager.models.sfo_document import SfoDocument


class SfoParseError(ValueError):
    pass


class SfoParser:
    MAGIC = b"\x00PSF"
    SUPPORTED_VERSION = 0x00000101

    HEADER_FORMAT = "<4sIIII"
    ENTRY_FORMAT = "<HHIII"

    HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
    ENTRY_SIZE = struct.calcsize(ENTRY_FORMAT)

    FORMAT_STRING = 0x0204
    FORMAT_INTEGER = 0x0404

    MAX_FILE_SIZE = 64 * 1024
    MAX_ENTRY_COUNT = 128
    MAX_KEY_LENGTH = 128

    KEY_PATTERN = re.compile(r"[A-Z0-9_]+")

    def parse(self, data: bytes) -> SfoDocument:
        if len(data) < self.HEADER_SIZE:
            raise SfoParseError("Incomplete SFO header.")

        if len(data) > self.MAX_FILE_SIZE:
            raise SfoParseError("SFO exceeds permitted size.")

        (
            magic,
            version,
            key_table_offset,
            data_table_offset,
            entry_count,
        ) = struct.unpack_from(self.HEADER_FORMAT, data)

        if magic != self.MAGIC:
            raise SfoParseError("Invalid SFO signature.")

        if version != self.SUPPORTED_VERSION:
            raise SfoParseError("Unsupported SFO version.")

        if not 1 <= entry_count <= self.MAX_ENTRY_COUNT:
            raise SfoParseError("Invalid SFO entry count.")

        table_end = self.HEADER_SIZE + entry_count * self.ENTRY_SIZE

        if not (table_end <= key_table_offset < data_table_offset <= len(data)):
            raise SfoParseError("Invalid SFO table boundaries.")

        if data_table_offset % 4:
            raise SfoParseError("Unaligned SFO data table.")

        fields: dict[str, str | int] = {}
        key_regions: list[tuple[int, int]] = []
        data_regions: list[tuple[int, int]] = []

        for index in range(entry_count):
            position = self.HEADER_SIZE + index * self.ENTRY_SIZE

            (
                key_offset,
                data_format,
                data_length,
                max_length,
                data_offset,
            ) = struct.unpack_from(
                self.ENTRY_FORMAT,
                data,
                position,
            )

            key_start = key_table_offset + key_offset

            if not key_table_offset <= key_start < data_table_offset:
                raise SfoParseError("Invalid SFO key offset.")

            key_end = data.find(
                b"\x00",
                key_start,
                min(
                    data_table_offset,
                    key_start + self.MAX_KEY_LENGTH + 1,
                ),
            )

            if key_end == -1:
                raise SfoParseError("Unterminated or oversized SFO key.")

            try:
                key = data[key_start:key_end].decode("ascii")
            except UnicodeDecodeError as exc:
                raise SfoParseError("Invalid SFO key encoding.") from exc

            if not self.KEY_PATTERN.fullmatch(key):
                raise SfoParseError("Invalid SFO key name.")

            if key in fields:
                raise SfoParseError(f"Duplicate SFO key: {key}")

            key_regions.append((key_start, key_end + 1))

            if data_offset % 4:
                raise SfoParseError(f"Unaligned SFO value: {key}")

            if not 0 < data_length <= max_length:
                raise SfoParseError(f"Invalid SFO value length: {key}")

            value_start = data_table_offset + data_offset
            value_end = value_start + data_length
            allocation_end = value_start + max_length

            if not (data_table_offset <= value_start < value_end <= allocation_end <= len(data)):
                raise SfoParseError(f"SFO value exceeds data boundaries: {key}")

            data_regions.append((value_start, allocation_end))

            raw = data[value_start:value_end]

            fields[key] = self._decode_value(
                key,
                data_format,
                raw,
            )

        self._validate_regions(key_regions, "key")
        self._validate_regions(data_regions, "data")

        return SfoDocument(
            version=version,
            fields=MappingProxyType(fields),
        )

    def _decode_value(
        self,
        key: str,
        data_format: int,
        raw: bytes,
    ) -> str | int:
        if data_format == self.FORMAT_STRING:
            if not raw.endswith(b"\x00"):
                raise SfoParseError(f"Unterminated SFO string: {key}")

            content = raw[:-1]

            if b"\x00" in content:
                raise SfoParseError(f"Embedded null in SFO string: {key}")

            try:
                return content.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise SfoParseError(f"Invalid SFO string encoding: {key}") from exc

        if data_format == self.FORMAT_INTEGER:
            if len(raw) != 4:
                raise SfoParseError(f"Invalid SFO integer length: {key}")

            return struct.unpack("<I", raw)[0]

        raise SfoParseError(f"Unsupported SFO data format: 0x{data_format:04X}")

    @staticmethod
    def _validate_regions(
        regions: list[tuple[int, int]],
        region_type: str,
    ) -> None:
        previous_end = 0

        for start, end in sorted(regions):
            if start < previous_end:
                raise SfoParseError(f"Overlapping SFO {region_type} regions.")

            previous_end = end
