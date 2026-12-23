from collections.abc import Iterable
from pathlib import PurePosixPath, PureWindowsPath
from unicodedata import normalize

from rbmanager.models.package_item import PackageItem
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.companion_assets import companion_target


class PackageValidator:
    WINDOWS_RESERVED_NAMES = frozenset(
        {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            "CONIN$",
            "CONOUT$",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
            "COM¹",
            "COM²",
            "COM³",
            "LPT¹",
            "LPT²",
            "LPT³",
        }
    )

    ROOT_FILES = frozenset(
        {
            "ICON0.PNG",
            "PARAM.SFO",
            "PS3LOGO.DAT",
        }
    )

    ALLOWED_EXTENSIONS = frozenset(
        {
            ".mogg",
            ".milo_ps3",
            ".png_ps3",
            ".voc",
            ".xvocab",
            ".usr",
            ".vnn",
            ".pan",
            ".mid",
        }
    )

    MARKER_EXTENSIONS = frozenset(
        {
            ".mid_ok",
            ".mogg_ok",
            ".bin_ok",
        }
    )

    ALLOWED_FLAGS = frozenset(
        {
            0x00000003,
            0x80000002,
            0x80000003,
            0x80000004,
        }
    )

    EXECUTABLE_EXTENSIONS = frozenset(
        {
            ".exe",
            ".dll",
            ".self",
            ".sprx",
            ".elf",
            ".app",
            ".sh",
            ".bat",
            ".cmd",
            ".ps1",
            ".py",
            ".js",
            ".jar",
            ".dylib",
            ".so",
        }
    )

    @classmethod
    def is_reserved_name(cls, name: str) -> bool:
        stem = name.split(".", 1)[0].rstrip(" ").upper()
        return stem in cls.WINDOWS_RESERVED_NAMES

    @classmethod
    def is_safe_path(cls, name: str) -> bool:
        if not name or "\\" in name:
            return False

        if any(ord(char) < 32 or ord(char) == 127 for char in name):
            return False

        path = PurePosixPath(name)
        windows_path = PureWindowsPath(name)

        if path.is_absolute() or windows_path.drive or windows_path.root:
            return False

        if any(part in {"", ".", ".."} for part in name.split("/")):
            return False

        if any(
            part.endswith((".", " "))
            or any(char in part for char in '<>:"|?*')
            or cls.is_reserved_name(part)
            for part in path.parts
        ):
            return False

        return True

    def validate_item(
        self,
        name: str,
        size: int,
        flags: int,
    ) -> tuple[ValidationIssue, ...]:
        errors: list[ValidationIssue] = []

        def reject(code: str, message: str) -> None:
            errors.append(ValidationIssue(code, message, name))

        if not self.is_safe_path(name):
            reject("unsafe_path", "Unsafe package item path.")
            return tuple(errors)

        if flags not in self.ALLOWED_FLAGS:
            reject("unsupported_flags", f"Unsupported flags: {flags:#010x}")
            return tuple(errors)

        if size < 0:
            reject("invalid_size", "Negative item size.")
            return tuple(errors)

        path = PurePosixPath(name)
        parts = path.parts
        kind = flags & 0xFF
        extension = path.suffix.lower()
        filename = path.name.lower()

        if kind == 0x04:
            if size != 0:
                reject("invalid_directory", "Directory contains data.")

            if parts[0] != "USRDIR":
                reject("unexpected_directory", "Unexpected directory.")

            return tuple(errors)

        if filename == "eboot.bin" or extension in self.EXECUTABLE_EXTENSIONS:
            reject("executable", "Executable content is not permitted.")
            return tuple(errors)

        if kind == 0x02 and extension != ".edat":
            reject("invalid_item_type", "Unexpected NPDRM item type.")
            return tuple(errors)

        if len(parts) == 1:
            if name not in self.ROOT_FILES:
                reject("unexpected_root_file", "Unexpected root-level file.")

            return tuple(errors)

        if len(parts) < 4 or parts[0] != "USRDIR" or parts[2] != "songs":
            reject("unexpected_location", "File is outside the DLC songs directory.")
            return tuple(errors)

        if extension == ".dta":
            if len(parts) != 4 or filename != "songs.dta":
                reject("unexpected_dta", "Unexpected DTA filename or location.")

            return tuple(errors)

        if len(parts) < 5:
            reject("unexpected_location", "Asset is outside a song directory.")
            return tuple(errors)

        if extension == ".edat":
            if not filename.endswith(".mid.edat"):
                reject("unexpected_edat", "Only MIDI EDAT assets are permitted.")

            return tuple(errors)

        if extension == ".bin":
            if not filename.endswith("_weights.bin") or path.parent.name != "gen":
                reject("unexpected_binary", "Unrecognized binary asset.")

            return tuple(errors)

        if extension in self.MARKER_EXTENSIONS:
            if size != 0:
                reject("invalid_marker", "Marker files must be empty.")

            if extension == ".bin_ok" and (
                not filename.endswith("_weights.bin_ok") or path.parent.name != "gen"
            ):
                reject("invalid_marker", "Unexpected binary marker file.")

            return tuple(errors)

        if extension not in self.ALLOWED_EXTENSIONS and companion_target(name) is None:
            reject("unsupported_extension", f"Unsupported extension: {extension}")

        return tuple(errors)

    def validate_items(
        self,
        items: Iterable[PackageItem],
    ) -> ValidationResult:
        errors: list[ValidationIssue] = []
        seen: dict[str, tuple[str, bool]] = {}

        for item in items:
            name = item.name

            item_errors = self.validate_item(
                name,
                item.data_size,
                item.flags,
            )

            errors.extend(item_errors)

            if not self.is_safe_path(name):
                continue

            canonical = normalize("NFC", name).casefold()

            if canonical in seen:
                errors.append(
                    ValidationIssue(
                        "duplicate_path",
                        "Duplicate or conflicting package path.",
                        name,
                    )
                )
                continue

            seen[canonical] = (
                name,
                item.is_directory,
            )

        for canonical, (name, _) in seen.items():
            for parent in PurePosixPath(canonical).parents:
                parent_entry = seen.get(parent.as_posix())

                if parent_entry is None:
                    continue

                parent_name, parent_is_directory = parent_entry

                if not parent_is_directory:
                    errors.append(
                        ValidationIssue(
                            "path_collision",
                            f"Parent path is a file: {parent_name}",
                            name,
                        )
                    )
                    break

        return ValidationResult(errors=tuple(errors))
