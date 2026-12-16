import struct

from typing import BinaryIO

from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.models.item_table_result import ItemTableResult
from rbmanager.vendor.pykg import engine

class PackageStructureValidator:
    MAX_PACKAGE_SIZE = 32 * 1024**3
    MAX_ITEM_COUNT = 100_000
    MAX_METADATA_COUNT = 256
    MAX_METADATA_SIZE = 1024**2
    MAX_FILENAME_SIZE = 1024
    MAX_FILE_SIZE = 512 * 1024**2
    MAX_TOTAL_FILENAME_SIZE = 32 * 1024**2
    ITEM_ALIGNMENT = 16

    SUPPORTED_RELEASE_TYPES = frozenset({
        0x0000,  # Debug
        0x8000,  # Retail
    })

    KNOWN_METADATA_SIZES = {
        0x01: 4,
        0x02: 4,
        0x03: 4,
        0x04: 8,
        0x05: 4,
        0x06: 12,
        0x07: 24,
        0x08: 8,
        0x09: 8,
    }

    REQUIRED_METADATA_IDS = frozenset({
        0x01,
        0x02,
        0x03,
        0x04,
        0x05,
    })

    def validate_header(self, stream: BinaryIO) -> ValidationResult:
        errors: list[ValidationIssue] = []

        def reject(code: str, message: str) -> None:
            errors.append(ValidationIssue(code, message))

        stream.seek(0, 2)
        actual_size = stream.tell()
        stream.seek(0)

        if actual_size > self.MAX_PACKAGE_SIZE:
            reject("package_too_large", "Package exceeds the size limit.")
            return ValidationResult(errors=tuple(errors))

        if actual_size < engine.HDR_SIZE:
            reject("truncated_header", "Package header is incomplete.")
            return ValidationResult(errors=tuple(errors))

        try:
            header = engine.read_header(stream)
        except ValueError as exc:
            reject("invalid_header", str(exc))
            return ValidationResult(errors=tuple(errors))

        total_size = header["total_size"]
        data_offset = header["data_offset"]
        data_size = header["data_size"]
        meta_offset = header["meta_offset"]
        meta_count = header["meta_count"]
        item_count = header["item_count"]

        if total_size != actual_size:
            reject(
                "size_mismatch",
                "Declared package size differs from actual file size.",
            )

        if header["release_type"] not in self.SUPPORTED_RELEASE_TYPES:
            reject("unsupported_release_type", "Unsupported package release type.")

        if not 0 < item_count <= self.MAX_ITEM_COUNT:
            reject("invalid_item_count", "Package item count exceeds permitted limits.")

        if not 0 < meta_count <= self.MAX_METADATA_COUNT:
            reject("invalid_metadata_count", "Invalid metadata packet count.")

        if not engine.HDR_SIZE <= meta_offset < data_offset:
            reject("invalid_metadata_offset", "Metadata offset is outside permitted bounds.")

        if data_offset > actual_size:
            reject("invalid_data_offset", "Data offset exceeds package size.")

        if data_offset - meta_offset > self.MAX_METADATA_SIZE:
            reject("metadata_too_large", "Metadata region exceeds the size limit.")

        if data_size <= 0:
            reject("invalid_data_size", "Package data region is empty.")

        if data_offset + data_size > actual_size:
            reject("data_out_of_bounds", "Data region extends beyond the package.")

        table_size = item_count * engine.ITEM_RECORD_SIZE

        if table_size > data_size:
            reject("item_table_out_of_bounds", "Item table exceeds the data region.")

        if meta_offset != engine.HDR_SIZE + engine.PKG_DIGEST_BLOCK:
            reject(
                "invalid_header_layout",
                "Unexpected header and digest region size.",
            )

        if header["metadata_size"] != data_offset - meta_offset:
            reject(
                "metadata_size_mismatch",
                "Declared metadata size differs from actual metadata region.",
            )

        if header["metadata_size"] < engine.PKG_DIGEST_BLOCK:
            reject(
                "invalid_metadata_size",
                "Metadata region cannot contain the required digest block.",
            )

        if total_size - data_offset - data_size != engine.PKG_FOOTER_SIZE:
            reject(
                "invalid_footer_size",
                "Unexpected package footer size.",
            )

        return ValidationResult(errors=tuple(errors))

    def validate_metadata(self, stream: BinaryIO) -> ValidationResult:
        header_result = self.validate_header(stream)

        if not header_result.is_valid:
            return header_result

        header = engine.read_header(stream)

        errors: list[ValidationIssue] = []
        warnings: list[ValidationIssue] = []

        def reject(code: str, message: str) -> None:
            errors.append(ValidationIssue(code, message))

        metadata_offset = header["meta_offset"]
        metadata_size = header["metadata_size"]
        metadata_count = header["meta_count"]

        stream.seek(metadata_offset)
        blob = stream.read(metadata_size)

        if len(blob) != metadata_size:
            reject(
                "truncated_metadata",
                "Metadata region is incomplete.",
            )
            return ValidationResult(errors=tuple(errors))

        packet_boundary = metadata_size - engine.PKG_DIGEST_BLOCK

        position = 0
        seen: set[int] = set()

        for _ in range(metadata_count):
            if position + 8 > packet_boundary:
                reject(
                    "truncated_metadata_packet",
                    "Metadata packet header exceeds permitted bounds.",
                )
                break

            packet_id, packet_size = struct.unpack_from(
                ">II",
                blob,
                position,
            )

            position += 8

            if packet_size > packet_boundary - position:
                reject(
                    "metadata_packet_out_of_bounds",
                    f"Metadata packet {packet_id:#04x} exceeds permitted bounds.",
                )
                break

            if packet_id in seen:
                reject(
                    "duplicate_metadata_packet",
                    f"Duplicate metadata packet: {packet_id:#04x}",
                )

            seen.add(packet_id)

            expected_size = self.KNOWN_METADATA_SIZES.get(packet_id)

            if expected_size is None:
                reject(
                    "unsupported_metadata_packet",
                    f"Unsupported metadata packet: {packet_id:#04x}",
                )

            elif packet_size != expected_size:
                reject(
                    "invalid_metadata_packet_size",
                    f"Packet {packet_id:#04x} declares {packet_size} bytes; "
                    f"expected {expected_size}.",
                )

            position += packet_size

        missing = self.REQUIRED_METADATA_IDS - seen

        for packet_id in sorted(missing):
            reject(
                "missing_metadata_packet",
                f"Required metadata packet missing: {packet_id:#04x}",
            )

        remaining = packet_boundary - position

        if remaining > 0 and not errors:
            warnings.append(
                ValidationIssue(
                    "additional_metadata_bytes",
                    f"{remaining} additional bytes precede the metadata digest.",
                )
            )

        return ValidationResult(
            errors=tuple(errors),
            warnings=tuple(warnings),
        )

    def validate_item_table(
        self,
        stream: BinaryIO,
    ) -> ValidationResult:
        return self.read_item_table(stream).validation

    def read_item_table(
        self,
        stream: BinaryIO,
    ) -> ItemTableResult:
        metadata_result = self.validate_metadata(stream)

        if not metadata_result.is_valid:
            return ItemTableResult(
                validation=metadata_result,
            )

        header = engine.read_header(stream)

        errors: list[ValidationIssue] = []
        warnings = list(metadata_result.warnings)

        def reject(code: str, message: str) -> None:
            errors.append(ValidationIssue(code, message))

        item_count = header["item_count"]
        data_size = header["data_size"]
        table_size = item_count * engine.ITEM_RECORD_SIZE

        if data_size % self.ITEM_ALIGNMENT:
            reject(
                "unaligned_data_region",
                "Package data region is not 16-byte aligned.",
            )
            return ItemTableResult(
                validation=ValidationResult(
                    errors=tuple(errors),
                    warnings=tuple(warnings),
                ),
            )

        table = engine.decrypt_region(
            stream,
            header,
            0,
            table_size,
        )

        if len(table) != table_size:
            reject(
                "truncated_item_table",
                "Decrypted item table is incomplete.",
            )
            return ItemTableResult(
                validation=ValidationResult(
                    errors=tuple(errors),
                    warnings=tuple(warnings),
                ),
            )

        name_ranges: list[tuple[int, int, int]] = []
        file_ranges: list[tuple[int, int, int]] = []

        total_filename_size = 0

        for index in range(item_count):
            (
                name_offset,
                name_size,
                file_offset,
                file_size,
                flags,
                reserved,
            ) = struct.unpack_from(
                engine.ITEM_FMT,
                table,
                index * engine.ITEM_RECORD_SIZE,
            )

            label = f"Item {index + 1}"

            is_directory = (
                flags & 0xFF
            ) == engine.FLAG_DIR

            # Filename size validation.

            if not 0 < name_size <= self.MAX_FILENAME_SIZE:
                reject(
                    "invalid_filename_size",
                    f"{label}: invalid filename size.",
                )

            total_filename_size += name_size

            # Filename alignment validation.

            if name_offset % self.ITEM_ALIGNMENT:
                reject(
                    "unaligned_filename_offset",
                    f"{label}: filename offset is not aligned.",
                )

            # Filename boundary validation.

            name_end = name_offset + name_size

            if name_offset < table_size:
                reject(
                    "filename_overlaps_table",
                    f"{label}: filename overlaps item table.",
                )

            if name_end > data_size:
                reject(
                    "filename_out_of_bounds",
                    f"{label}: filename exceeds data region.",
                )

            if name_size:
                name_ranges.append(
                    (name_offset, name_end, index)
                )

            # Reserved field validation.

            if reserved != 0:
                reject(
                    "invalid_reserved_field",
                    f"{label}: reserved field is nonzero.",
                )

            # Directory validation.

            if is_directory:
                if file_size != 0:
                    reject(
                        "directory_contains_data",
                        f"{label}: directory declares file data.",
                    )

                if file_offset > data_size:
                    reject(
                        "directory_offset_out_of_bounds",
                        f"{label}: directory offset exceeds data region.",
                    )

                continue

            # Individual file size validation.

            if file_size > self.MAX_FILE_SIZE:
                reject(
                    "file_too_large",
                    f"{label}: file exceeds permitted size.",
                )

            # File alignment validation.

            if file_offset % self.ITEM_ALIGNMENT:
                reject(
                    "unaligned_file_offset",
                    f"{label}: file offset is not aligned.",
                )

            # File boundary validation.

            file_end = file_offset + file_size

            if file_end > data_size:
                reject(
                    "file_out_of_bounds",
                    f"{label}: file exceeds data region.",
                )

            if file_size:
                if file_offset < table_size:
                    reject(
                        "file_overlaps_table",
                        f"{label}: file overlaps item table.",
                    )

                file_ranges.append(
                    (file_offset, file_end, index)
                )

        # Aggregate filename resource limit.

        if total_filename_size > self.MAX_TOTAL_FILENAME_SIZE:
            reject(
                "filename_storage_limit_exceeded",
                "Combined filename sizes exceed permitted limits.",
            )

        # Detect overlapping ranges.

        for label, ranges in (
            ("filename", name_ranges),
            ("file", file_ranges),
        ):
            previous_end = 0

            for start, end, index in sorted(ranges):
                if start < previous_end:
                    reject(
                        f"overlapping_{label}_ranges",
                        f"Item {index + 1}: overlapping {label} region.",
                    )

                previous_end = max(previous_end, end)

        # Ensure filenames precede file payloads.

        if name_ranges and file_ranges:
            names_end = max(
                end for _, end, _ in name_ranges
            )

            files_start = min(
                start for start, _, _ in file_ranges
            )

            if names_end > files_start:
                reject(
                    "interleaved_item_regions",
                    "Filename and file data regions overlap "
                    "or are interleaved.",
                )

        validation = ValidationResult(
            errors=tuple(errors),
            warnings=tuple(warnings),
        )

        return ItemTableResult(
            validation=validation,
            header=header if validation.is_valid else None,
            table=table if validation.is_valid else b"",
        )
