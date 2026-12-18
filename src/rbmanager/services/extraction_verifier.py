from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from rbmanager.models.package_item import PackageItem
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult


class ExtractionVerifier:
    @staticmethod
    def _is_redirected(path: Path) -> bool:
        return path.is_symlink() or path.is_junction()

    def validate(
        self,
        root: Path,
        items: Iterable[PackageItem],
    ) -> ValidationResult:
        errors: list[ValidationIssue] = []

        expected_files: dict[str, int] = {}
        expected_directories: set[str] = set()

        for item in items:
            if item.is_directory:
                expected_directories.add(item.name)
            elif item.is_file:
                expected_files[item.name] = item.data_size

            # Include implicitly created parent directories.
            for parent in PurePosixPath(item.name).parents:
                if parent != PurePosixPath("."):
                    expected_directories.add(parent.as_posix())

        if self._is_redirected(root) or not root.is_dir():
            return ValidationResult(
                errors=(
                    ValidationIssue(
                        code="invalid_extraction_root",
                        message="Extraction root is missing or unsafe.",
                        path=str(root),
                    ),
                )
            )

        actual_files: dict[str, int] = {}
        actual_directories: set[str] = set()

        pending = [root]

        while pending:
            directory = pending.pop()

            for path in directory.iterdir():
                relative = path.relative_to(root).as_posix()

                if self._is_redirected(path):
                    errors.append(
                        ValidationIssue(
                            code="redirected_extracted_path",
                            message=("Extracted path is a symbolic link or junction."),
                            path=relative,
                        )
                    )
                    continue

                if path.is_dir():
                    actual_directories.add(relative)
                    pending.append(path)
                elif path.is_file():
                    actual_files[relative] = path.stat().st_size
                else:
                    errors.append(
                        ValidationIssue(
                            code="unsupported_extracted_item",
                            message="Unexpected filesystem item type.",
                            path=relative,
                        )
                    )

        for name in sorted(expected_files.keys() - actual_files.keys()):
            errors.append(
                ValidationIssue(
                    code="missing_extracted_file",
                    message="Expected extracted file is missing.",
                    path=name,
                )
            )

        for name in sorted(actual_files.keys() - expected_files.keys()):
            errors.append(
                ValidationIssue(
                    code="unexpected_extracted_file",
                    message="Unexpected file found in extraction.",
                    path=name,
                )
            )

        for name in sorted(expected_files.keys() & actual_files.keys()):
            expected_size = expected_files[name]
            actual_size = actual_files[name]

            if actual_size != expected_size:
                errors.append(
                    ValidationIssue(
                        code="extracted_file_size_mismatch",
                        message=(f"Expected {expected_size} bytes, found {actual_size} bytes."),
                        path=name,
                    )
                )

        for name in sorted(expected_directories - actual_directories):
            errors.append(
                ValidationIssue(
                    code="missing_extracted_directory",
                    message="Expected extracted directory is missing.",
                    path=name,
                )
            )

        for name in sorted(actual_directories - expected_directories):
            errors.append(
                ValidationIssue(
                    code="unexpected_extracted_directory",
                    message="Unexpected directory found in extraction.",
                    path=name,
                )
            )

        return ValidationResult(errors=tuple(errors))
