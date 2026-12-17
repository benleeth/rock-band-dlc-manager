from dataclasses import dataclass

from rbmanager.models.validation_result import ValidationResult


@dataclass(frozen=True, slots=True)
class ItemTableResult:
    validation: ValidationResult
    header: dict | None = None
    table: bytes = b""

    @property
    def is_valid(self) -> bool:
        return self.validation.is_valid
