import re

from rbmanager.models.sfo_document import SfoDocument
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult


class PackageTargetValidator:
    CONTENT_ID_PATTERN = re.compile(
        r"[A-Z]{2}[0-9]{4}-"
        r"(?P<title_id>[A-Z]{4}[0-9]{5})"
        r"_[0-9]{2}-"
        r"[A-Za-z0-9_-]+"
    )

    MAX_CONTENT_ID_LENGTH = 48

    def validate(
        self,
        content_id: str,
        sfo: SfoDocument,
    ) -> ValidationResult:
        if not content_id or len(content_id) > self.MAX_CONTENT_ID_LENGTH:
            return ValidationResult(
                errors=(
                    ValidationIssue(
                        "invalid_content_id_length",
                        "Content ID length is invalid.",
                    ),
                ),
            )

        match = self.CONTENT_ID_PATTERN.fullmatch(content_id)

        if match is None:
            return ValidationResult(
                errors=(
                    ValidationIssue(
                        "invalid_content_id",
                        "Content ID format is invalid.",
                    ),
                ),
            )

        content_title_id = match.group("title_id")

        if content_title_id != sfo.title_id:
            return ValidationResult(
                errors=(
                    ValidationIssue(
                        "installation_target_mismatch",
                        (
                            f"Content ID targets {content_title_id}, "
                            f"but PARAM.SFO targets {sfo.title_id}."
                        ),
                        "PARAM.SFO",
                    ),
                ),
            )

        return ValidationResult()
