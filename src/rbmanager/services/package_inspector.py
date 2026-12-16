from typing import BinaryIO

from rbmanager.models.package_inspection_result import (
    PackageInspectionResult,
)
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.package_component_validator import (
    PackageComponentValidator,
)
from rbmanager.services.package_item_reader import PackageItemReader
from rbmanager.services.package_validator import PackageValidator

class PackageInspector:
    def __init__(self) -> None:
        self.reader = PackageItemReader()
        self.validator = PackageValidator()
        self.component_validator = PackageComponentValidator()

    def inspect(
        self,
        stream: BinaryIO,
    ) -> PackageInspectionResult:
        read_result = self.reader.read(stream)

        if not read_result.is_valid:
            return PackageInspectionResult(
                validation=read_result.validation,
            )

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

        return PackageInspectionResult(
            validation=validation,
            items=(
                read_result.items
                if validation.is_valid
                else ()
            ),
        )
