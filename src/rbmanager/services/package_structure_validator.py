from typing import BinaryIO

from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.vendor.pykg import engine

class PackageStructureValidator:
    MAX_PACKAGE_SIZE = 32 * 1024**3
    MAX_ITEM_COUNT = 100_000
    MAX_METADATA_COUNT = 256
    MAX_METADATA_SIZE = 1024**2

    SUPPORTED_RELEASE_TYPES = frozenset({
        0x0000,  # Debug
        0x8000,  # Retail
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

        return ValidationResult(errors=tuple(errors))
