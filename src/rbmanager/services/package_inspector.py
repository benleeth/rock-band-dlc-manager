from typing import BinaryIO

from rbmanager.models.item_read_result import ItemReadResult
from rbmanager.models.package_inspection_result import (
    PackageInspectionResult,
)
from rbmanager.models.sfo_document import SfoDocument
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.parsers.sfo import SfoParseError, SfoParser
from rbmanager.services.package_component_validator import (
    PackageComponentValidator,
)
from rbmanager.services.package_item_reader import PackageItemReader
from rbmanager.services.package_payload_reader import (
    PackagePayloadReader,
    PayloadReadError,
)
from rbmanager.services.package_sfo_validator import PackageSfoValidator
from rbmanager.services.package_signature_validator import (
    PackageSignatureValidator,
)
from rbmanager.services.package_target_validator import PackageTargetValidator
from rbmanager.services.package_validator import PackageValidator


class PackageInspector:
    def __init__(self) -> None:
        self.reader = PackageItemReader()
        self.validator = PackageValidator()
        self.component_validator = PackageComponentValidator()
        self.payload_reader = PackagePayloadReader()
        self.signature_validator = PackageSignatureValidator()
        self.sfo_parser = SfoParser()
        self.sfo_validator = PackageSfoValidator()
        self.target_validator = PackageTargetValidator()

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
        content_result = self.validator.validate_items(read_result.items)

        validation = ValidationResult(
            errors=read_result.validation.errors + content_result.errors,
            warnings=read_result.validation.warnings + content_result.warnings,
        )

        if not validation.is_valid:
            return PackageInspectionResult(
                validation=validation,
            )

        # Required component validation
        component_result = self.component_validator.validate(read_result.items)

        validation = ValidationResult(
            errors=validation.errors + component_result.errors,
            warnings=validation.warnings + component_result.warnings,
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
            errors=validation.errors + signature_result.errors,
            warnings=validation.warnings + signature_result.warnings,
        )

        if not validation.is_valid:
            return PackageInspectionResult(
                validation=validation,
            )

        # PARAM.SFO structure and metadata validation
        sfo_result, sfo_document = self._validate_sfo(
            stream,
            read_result,
        )

        validation = ValidationResult(
            errors=validation.errors + sfo_result.errors,
            warnings=validation.warnings + sfo_result.warnings,
        )

        if not validation.is_valid:
            return PackageInspectionResult(
                validation=validation,
            )

        # Ensure validated metadata is available
        if read_result.header is None or sfo_document is None:
            return PackageInspectionResult(
                validation=ValidationResult(
                    errors=(
                        ValidationIssue(
                            "missing_validated_metadata",
                            "Validated package metadata is unavailable.",
                        ),
                    ),
                    warnings=validation.warnings,
                ),
            )

        # Installation target consistency validation
        target_result = self.target_validator.validate(
            read_result.header["content_id"],
            sfo_document,
        )

        validation = ValidationResult(
            errors=validation.errors + target_result.errors,
            warnings=validation.warnings + target_result.warnings,
        )

        if not validation.is_valid:
            return PackageInspectionResult(
                validation=validation,
            )

        return PackageInspectionResult(
            validation=validation,
            items=read_result.items,
            header=read_result.header,
            sfo=sfo_document,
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

            required = self.signature_validator.required_prefix_size(item)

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

    def _validate_sfo(
        self,
        stream: BinaryIO,
        read_result: ItemReadResult,
    ) -> tuple[ValidationResult, SfoDocument | None]:
        header = read_result.header

        if header is None:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "missing_validated_header",
                            "Validated package header is unavailable.",
                        ),
                    )
                ),
                None,
            )

        item = next(
            (item for item in read_result.items if item.name == "PARAM.SFO" and item.is_file),
            None,
        )

        if item is None:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "missing_sfo",
                            "PARAM.SFO is unavailable.",
                            "PARAM.SFO",
                        ),
                    )
                ),
                None,
            )

        if item.data_size > self.sfo_parser.MAX_FILE_SIZE:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "sfo_too_large",
                            "PARAM.SFO exceeds permitted size.",
                            item.name,
                        ),
                    )
                ),
                None,
            )

        try:
            data = self.payload_reader.read(
                stream,
                header,
                item,
            )

            document = self.sfo_parser.parse(data)

        except (PayloadReadError, OSError) as exc:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "sfo_read_failed",
                            str(exc),
                            item.name,
                        ),
                    )
                ),
                None,
            )

        except SfoParseError as exc:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "invalid_sfo_structure",
                            str(exc),
                            item.name,
                        ),
                    )
                ),
                None,
            )

        validation = self.sfo_validator.validate(document)

        return (
            validation,
            document if validation.is_valid else None,
        )
