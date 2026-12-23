from pathlib import PurePosixPath
from typing import BinaryIO

from rbmanager.models.item_read_result import ItemReadResult
from rbmanager.models.package_inspection_result import (
    PackageInspectionResult,
)
from rbmanager.models.sfo_document import SfoDocument
from rbmanager.models.song import Song
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.parsers.dta import DtaParseError, DtaParser
from rbmanager.parsers.sfo import SfoParseError, SfoParser
from rbmanager.services.dta_content_validator import DtaContentValidator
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
from rbmanager.services.song_asset_validator import SongAssetValidator


class PackageInspector:
    def __init__(self) -> None:
        self.asset_validator = SongAssetValidator()
        self.component_validator = PackageComponentValidator()
        self.dta_parser = DtaParser()
        self.dta_validator = DtaContentValidator()
        self.payload_reader = PackagePayloadReader()
        self.reader = PackageItemReader()
        self.sfo_parser = SfoParser()
        self.sfo_validator = PackageSfoValidator()
        self.signature_validator = PackageSignatureValidator()
        self.target_validator = PackageTargetValidator()
        self.validator = PackageValidator()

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

        # DTA content and song asset validation
        dta_result, songs, dta_path, dta_encoding = self._validate_dta(
            stream,
            read_result,
        )

        validation = ValidationResult(
            errors=validation.errors + dta_result.errors,
            warnings=validation.warnings + dta_result.warnings,
        )

        if not validation.is_valid:
            return PackageInspectionResult(
                validation=validation,
            )

        result = PackageInspectionResult(
            validation=validation,
            items=read_result.items,
            header=read_result.header,
            sfo=sfo_document,
            songs=songs,
            dta_path=dta_path,
            dta_encoding=dta_encoding,
        )

        # Only a referenced song can be individually excluded.
        variants = [w for w in validation.warnings if w.code == "unverified_mogg"]
        if len(variants) != len(result.song_warnings):
            return PackageInspectionResult(
                validation=ValidationResult(
                    errors=(
                        ValidationIssue(
                            "invalid_file_signature",
                            "Unverified MOGG outside the declared song assets.",
                        ),
                    ),
                    warnings=tuple(w for w in validation.warnings if w.code != "unverified_mogg"),
                )
            )
        return result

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
                    if (
                        item.name.endswith(".mogg")
                        and prefix == bytes.fromhex("0d000000")
                        and item.data_size > 3412
                    ):
                        # Observed version and 0x0d54 offset. Keep all other variants strict.
                        header_bytes = self.payload_reader.read_prefix(stream, header, item, 8)
                        if header_bytes == bytes.fromhex("0d000000540d0000"):
                            warnings.append(
                                ValidationIssue(
                                    "unverified_mogg",
                                    "Unverified MOGG header (0x0D instead of 0x0B). "
                                    "Playback may fail. Check this song individually.",
                                    item.name,
                                )
                            )
                            continue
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

    def _validate_dta(
        self,
        stream: BinaryIO,
        read_result: ItemReadResult,
    ) -> tuple[
        ValidationResult,
        tuple[Song, ...],
        str | None,
        str | None,
    ]:
        if read_result.header is None:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "missing_validated_header",
                            "Validated package header is unavailable.",
                        ),
                    ),
                ),
                (),
                None,
                None,
            )

        dta_item = next(
            (
                item
                for item in read_result.items
                if item.is_file and PurePosixPath(item.name).name == "songs.dta"
            ),
            None,
        )

        if dta_item is None:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "missing_songs_dta",
                            "Package contains no songs.dta file.",
                        ),
                    ),
                ),
                (),
                None,
                None,
            )

        try:
            data = self.payload_reader.read(
                stream,
                read_result.header,
                dta_item,
            )
        except (PayloadReadError, OSError) as exc:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "dta_read_failed",
                            str(exc),
                            dta_item.name,
                        ),
                    ),
                ),
                (),
                None,
                None,
            )

        try:
            try:
                content = data.decode("utf-8")
                encoding = "utf-8"
            except UnicodeDecodeError:
                content = data.decode("cp1252")
                encoding = "cp1252"
        except UnicodeDecodeError:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "invalid_dta_encoding",
                            "DTA could not be decoded as UTF-8 or CP1252.",
                            dta_item.name,
                        ),
                    ),
                ),
                (),
                None,
                None,
            )

        try:
            songs = tuple(self.dta_parser.parse(content))
        except DtaParseError as exc:
            return (
                ValidationResult(
                    errors=(
                        ValidationIssue(
                            "invalid_dta_structure",
                            str(exc),
                            dta_item.name,
                        ),
                    ),
                ),
                (),
                None,
                None,
            )

        content_result = self.dta_validator.validate(songs)

        if not content_result.is_valid:
            return content_result, (), None, None

        asset_result = self.asset_validator.validate(
            songs,
            read_result.items,
            dta_item.name,
        )

        validation = ValidationResult(
            errors=content_result.errors + asset_result.errors,
            warnings=content_result.warnings + asset_result.warnings,
        )

        if not validation.is_valid:
            return validation, (), None, None

        return validation, songs, dta_item.name, encoding
