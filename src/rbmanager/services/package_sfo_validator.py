import re

from rbmanager.models.sfo_document import SfoDocument
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult


class PackageSfoValidator:
    SUPPORTED_TITLE_IDS = frozenset(
        {
            "BLUS30050",
            "BLUS30282",
            "BLUS30463",
        }
    )

    REQUIRED_FIELDS = {
        "CATEGORY": str,
        "PARENTAL_LEVEL": int,
        "PS3_SYSTEM_VER": str,
        "TITLE": str,
        "TITLE_ID": str,
        "VERSION": str,
    }

    def validate(
        self,
        document: SfoDocument,
    ) -> ValidationResult:
        errors: list[ValidationIssue] = []

        for key, expected_type in self.REQUIRED_FIELDS.items():
            if key not in document.fields:
                errors.append(
                    ValidationIssue(
                        "missing_sfo_field",
                        f"Required SFO field is missing: {key}",
                        "PARAM.SFO",
                    )
                )
                continue

            value = document.fields[key]

            if type(value) is not expected_type:
                errors.append(
                    ValidationIssue(
                        "invalid_sfo_field_type",
                        f"Invalid SFO field type: {key}",
                        "PARAM.SFO",
                    )
                )

        if errors:
            return ValidationResult(errors=tuple(errors))

        if document.title_id not in self.SUPPORTED_TITLE_IDS:
            errors.append(
                ValidationIssue(
                    "unsupported_title_id",
                    f"Unsupported game title ID: {document.title_id}",
                    "PARAM.SFO",
                )
            )

        if document.category != "GD":
            errors.append(
                ValidationIssue(
                    "unsupported_sfo_category",
                    f"Unsupported SFO category: {document.category}",
                    "PARAM.SFO",
                )
            )

        if not document.title or not document.title.strip():
            errors.append(
                ValidationIssue(
                    "empty_sfo_title",
                    "SFO title cannot be empty.",
                    "PARAM.SFO",
                )
            )

        if not 0 <= document.fields["PARENTAL_LEVEL"] <= 11:
            errors.append(
                ValidationIssue(
                    "invalid_parental_level",
                    "SFO parental level is outside the permitted range.",
                    "PARAM.SFO",
                )
            )

        if not re.fullmatch(
            r"[0-9]{2}\.[0-9]{4}",
            document.fields["PS3_SYSTEM_VER"],
        ):
            errors.append(
                ValidationIssue(
                    "invalid_system_version",
                    "Invalid PS3 system version format.",
                    "PARAM.SFO",
                )
            )

        if not re.fullmatch(
            r"[0-9]{2}\.[0-9]{2}",
            document.fields["VERSION"],
        ):
            errors.append(
                ValidationIssue(
                    "invalid_sfo_version_field",
                    "Invalid SFO VERSION field format.",
                    "PARAM.SFO",
                )
            )

        return ValidationResult(errors=tuple(errors))
