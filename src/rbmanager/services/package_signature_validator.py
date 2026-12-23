from pathlib import PurePosixPath

from rbmanager.models.package_item import PackageItem
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.companion_assets import companion_target


class PackageSignatureValidator:
    PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

    ROOT_SIGNATURES = {
        "ICON0.PNG": (PNG_SIGNATURE,),
        "PS3LOGO.DAT": (PNG_SIGNATURE,),
        "PARAM.SFO": (b"\x00PSF",),
    }

    EXTENSION_SIGNATURES = {
        ".edat": (b"NPD\x00",),
        ".milo_ps3": (
            bytes.fromhex("AF DE BE CA"),
            bytes.fromhex("AF DE BE CB"),
            bytes.fromhex("AF DE BE CD"),
        ),
        ".mogg": (bytes.fromhex("0B 00 00 00"),),
        ".pan": (bytes.fromhex("50 02 3C 00"),),
        ".png_ps3": (
            bytes.fromhex("01 04 08 00"),
            bytes.fromhex("01 08 18 00"),
        ),
        ".usr": (b"USRI",),
        ".vnn": (b"XNNI",),
        ".voc": (b"FACE",),
        ".xvocab": (b"VCBI",),
        ".mid": (b"MThd",),
    }

    DEFERRED_EXTENSIONS = frozenset(
        {
            ".bin",
            ".dta",
        }
    )

    ALLOWED_EMPTY_EXTENSIONS = frozenset(
        {
            ".pan",
            ".mid_ok",
            ".mogg_ok",
            ".bin_ok",
        }
    )

    @classmethod
    def expected_signatures(
        cls,
        name: str,
    ) -> tuple[bytes, ...]:
        path = PurePosixPath(name)

        if len(path.parts) == 1:
            return cls.ROOT_SIGNATURES.get(name, ())

        if companion_target(name):
            if name.endswith(".bak"):
                return cls.EXTENSION_SIGNATURES[".milo_ps3"]
            return (cls.PNG_SIGNATURE,)

        return cls.EXTENSION_SIGNATURES.get(
            path.suffix.lower(),
            (),
        )

    @classmethod
    def required_prefix_size(
        cls,
        item: PackageItem,
    ) -> int:
        if not item.is_file or item.data_size == 0:
            return 0

        signatures = cls.expected_signatures(item.name)

        return max(
            (len(signature) for signature in signatures),
            default=0,
        )

    def validate(
        self,
        item: PackageItem,
        prefix: bytes,
    ) -> ValidationResult:
        def reject(
            code: str,
            message: str,
        ) -> ValidationResult:
            return ValidationResult(
                errors=(
                    ValidationIssue(
                        code,
                        message,
                        item.name,
                    ),
                ),
            )

        if item.is_directory:
            return ValidationResult()

        path = PurePosixPath(item.name)
        extension = path.suffix.lower()

        if item.data_size == 0:
            if extension in self.ALLOWED_EMPTY_EXTENSIONS:
                return ValidationResult()

            return reject(
                "empty_payload",
                "File payload is empty.",
            )

        # Some song packs use a single ASCII space in place of an empty PAN.
        if extension == ".pan" and item.data_size == 1 and prefix == b" ":
            return ValidationResult(
                warnings=(
                    ValidationIssue(
                        "pan_space_placeholder",
                        "PAN contains a single space. It will be preserved unchanged.",
                        item.name,
                    ),
                ),
            )

        if extension in self.DEFERRED_EXTENSIONS:
            return ValidationResult()

        signatures = self.expected_signatures(item.name)

        if not signatures:
            return reject(
                "unsupported_signature_type",
                "No signature policy exists for this file type.",
            )

        required_size = self.required_prefix_size(item)

        if item.data_size < required_size:
            return reject(
                "payload_too_small",
                "File is too small to contain its expected signature.",
            )

        if len(prefix) < required_size:
            return reject(
                "truncated_payload_prefix",
                "Could not read the complete file signature.",
            )

        if not any(prefix.startswith(signature) for signature in signatures):
            return reject(
                "invalid_file_signature",
                "File contents do not match the expected format.",
            )

        return ValidationResult()
