import struct
from typing import BinaryIO
from unicodedata import category

from rbmanager.models.item_read_result import ItemReadResult
from rbmanager.models.package_item import PackageItem
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.package_structure_validator import (
    PackageStructureValidator,
)
from rbmanager.vendor.pykg import engine

class PackageItemReader:
    def __init__(self) -> None:
        self.structure_validator = PackageStructureValidator()

    @staticmethod
    def decode_filename(raw: bytes) -> str:
        if not raw:
            raise ValueError("Filename is empty.")

        if b"\x00" in raw:
            raise ValueError("Filename contains null bytes.")

        try:
            name = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise ValueError(
                "Filename contains invalid UTF-8."
            ) from exc

        if "\ufffd" in name:
            raise ValueError(
                "Filename contains a replacement character."
            )

        if any(category(char) == "Cc" for char in name):
            raise ValueError(
                "Filename contains control characters."
            )

        if "\\" in name:
            raise ValueError(
                "Filename contains backslashes."
            )

        return name

    def read(self, stream: BinaryIO) -> ItemReadResult:
        structure = self.structure_validator.validate_item_table(
            stream
        )

        if not structure.is_valid:
            return ItemReadResult(validation=structure)

        header = engine.read_header(stream)

        errors: list[ValidationIssue] = []
        items: list[PackageItem] = []

        item_count = header["item_count"]
        table_size = item_count * engine.ITEM_RECORD_SIZE

        table = engine.decrypt_region(
            stream,
            header,
            0,
            table_size,
        )

        if len(table) != table_size:
            return ItemReadResult(
                validation=ValidationResult(
                    errors=(
                        ValidationIssue(
                            "truncated_item_table",
                            "Decrypted item table is incomplete.",
                        ),
                    ),
                    warnings=structure.warnings,
                )
            )

        for index in range(item_count):
            (
                name_offset,
                name_size,
                data_offset,
                data_size,
                flags,
                _reserved,
            ) = struct.unpack_from(
                engine.ITEM_FMT,
                table,
                index * engine.ITEM_RECORD_SIZE,
            )

            raw = engine.decrypt_region(
                stream,
                header,
                name_offset,
                name_size,
            )

            if len(raw) != name_size:
                errors.append(
                    ValidationIssue(
                        "truncated_filename",
                        f"Item {index + 1}: incomplete filename.",
                    )
                )
                continue

            try:
                name = self.decode_filename(raw)
            except ValueError as exc:
                errors.append(
                    ValidationIssue(
                        "invalid_filename",
                        f"Item {index + 1}: {exc}",
                    )
                )
                continue

            items.append(
                PackageItem(
                    name=name,
                    data_offset=data_offset,
                    data_size=data_size,
                    flags=flags,
                )
            )

        validation = ValidationResult(
            errors=tuple(errors),
            warnings=structure.warnings,
        )

        return ItemReadResult(
            validation=validation,
            items=tuple(items) if validation.is_valid else (),
        )
