from typing import BinaryIO

from rbmanager.models.package_inspection_result import (
    PackageInspectionResult,
)
from rbmanager.models.validation_result import ValidationResult
from rbmanager.models.item_read_result import ItemReadResult
from rbmanager.services.package_component_validator import (
    PackageComponentValidator,
)
from rbmanager.services.package_item_reader import PackageItemReader
from rbmanager.services.package_validator import PackageValidator
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.services.package_payload_reader import (
    PackagePayloadReader,
    PayloadReadError,
)
from rbmanager.services.package_signature_validator import (
    PackageSignatureValidator,
)

class PackageInspector:
    def __init__(self) -> None:
        self.reader = PackageItemReader()
        self.validator = PackageValidator()
        self.component_validator = PackageComponentValidator()
        self.payload_reader = PackagePayloadReader()
        self.signature_validator = PackageSignatureValidator()

    def inspect(
        self,
        stream: BinaryIO,
    ) -> PackageInspectionResult:
        read_result = self.reader.read(stream)

        if not read_result.is_valid:
            return PackageInspectionResult(
                validation=read_result.validation,
            )

        # Content policy validation
        content_result = self.validator.validate_items(
            read_result.items
        )

        validation = ValidationResult(
            errors=(
                read_result.validation.errors
                + content_result.errors
            ),
            warnings=(
                read_result.validation.warnings
                + content_result.warnings
            ),
        )

        if not validation.is_valid:
            return PackageInspectionResult(
                validation=validation,
            )

        # Required component validation
        component_result = self.component_validator.validate(
            read_result.items
        )

        validation = ValidationResult(
            errors=(
                validation.errors
                + component_result.errors
            ),
            warnings=(
                validation.warnings
                + component_result.warnings
            ),
        )

        if not validation.is_valid:
            return PackageInspectionResult(
                validation=validation,
            )

        # Decrypted payload signature validation
        signature_result = self._validate_signatures(
            stream,
            read_result,
        )

        validation = ValidationResult(
            errors=(
                validation.errors
                + signature_result.errors
            ),
            warnings=(
                validation.warnings
                + signature_result.warnings
            ),
        )

        return PackageInspectionResult(
            validation=validation,
            items=(
                read_result.items
                if validation.is_valid
                else ()
            ),
            header=(
                read_result.header
                if validation.is_valid
                else None
            ),
        )

    def _validate_signatures(
        self,
        stream: BinaryIO,
        read_result: ItemReadResult,
    ) -> ValidationResult:
        errors = []
        warnings = []

        header = read_result.header

        if header is None:
            return ValidationResult(
                errors=(
                    ValidationIssue(
                        "missing_validated_header",
                        "Validated package header is unavailable.",
                    ),
                ),
            )

        for item in read_result.items:
            if not item.is_file:
                continue

            required = self.signature_validator.required_prefix_size(
                item
            )

            prefix = b""

            if required:
                try:
                    prefix = self.payload_reader.read_prefix(
                        stream,
                        header,
                        item,
                        required,
                    )
                except (PayloadReadError, OSError) as exc:
                    errors.append(
                        ValidationIssue(
                            "payload_read_failed",
                            str(exc),
                            item.name,
                        )
                    )
                    continue

            result = self.signature_validator.validate(
                item,
                prefix,
            )

            errors.extend(result.errors)
            warnings.extend(result.warnings)

        return ValidationResult(
            errors=tuple(errors),
            warnings=tuple(warnings),
        )
