from collections.abc import Iterable
from pathlib import PurePosixPath

from rbmanager.models.package_item import PackageItem
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult

class PackageComponentValidator:
    REQUIRED_ROOT_FILES = frozenset({
        "ICON0.PNG",
        "PARAM.SFO",
        "PS3LOGO.DAT",
    })

    ALLOWED_EMPTY_EXTENSIONS = frozenset({
        ".pan",
        ".mid_ok",
        ".mogg_ok",
        ".bin_ok",
    })

    MAX_DTA_SIZE = 8 * 1024**2

    def validate(
        self,
        items: Iterable[PackageItem],
    ) -> ValidationResult:
        errors: list[ValidationIssue] = []

        items = tuple(items)

        files = {
            item.name: item
            for item in items
            if item.is_file
        }

        directories = {
            item.name
            for item in items
            if item.is_directory
        }

        def reject(
            code: str,
            message: str,
            path: str | None = None,
        ) -> None:
            errors.append(
                ValidationIssue(code, message, path)
            )

        # Required root files.

        for name in sorted(self.REQUIRED_ROOT_FILES):
            item = files.get(name)

            if item is None:
                reject(
                    "missing_root_file",
                    f"Required root file is missing: {name}",
                    name,
                )

            elif item.data_size == 0:
                reject(
                    "empty_root_file",
                    f"Required root file is empty: {name}",
                    name,
                )

        # Required root directory.

        if "USRDIR" not in directories:
            reject(
                "missing_usrdir",
                "Required USRDIR directory is missing.",
                "USRDIR",
            )

        # Locate songs.dta.

        dta_files = [
            item
            for item in files.values()
            if PurePosixPath(item.name).name == "songs.dta"
        ]

        if not dta_files:
            reject(
                "missing_songs_dta",
                "Package does not contain songs.dta.",
            )

        elif len(dta_files) > 1:
            reject(
                "multiple_songs_dta",
                "Package contains multiple songs.dta files.",
            )

        # Validate DTA sizes.

        for item in dta_files:
            if item.data_size == 0:
                reject(
                    "empty_songs_dta",
                    "Song metadata file is empty.",
                    item.name,
                )

            elif item.data_size > self.MAX_DTA_SIZE:
                reject(
                    "songs_dta_too_large",
                    "Song metadata exceeds permitted size.",
                    item.name,
                )

        # Validate song assets.

        if len(dta_files) == 1:
            songs_directory = PurePosixPath(
                dta_files[0].name
            ).parent

            assets = []

            for item in files.values():
                path = PurePosixPath(item.name)

                if not path.is_relative_to(songs_directory):
                    continue

                relative = path.relative_to(songs_directory)

                if len(relative.parts) < 2:
                    continue

                assets.append(item)

            if not any(item.data_size > 0 for item in assets):
                reject(
                    "missing_song_assets",
                    "Package contains no nonempty song assets.",
                    songs_directory.as_posix(),
                )

        # Reject unexpected empty files.

        for item in files.values():
            path = PurePosixPath(item.name)

            if item.data_size != 0:
                continue

            if item.name in self.REQUIRED_ROOT_FILES:
                continue

            if path.name == "songs.dta":
                continue

            if path.suffix.lower() in self.ALLOWED_EMPTY_EXTENSIONS:
                continue

            reject(
                "unexpected_empty_file",
                "File is unexpectedly empty.",
                item.name,
            )

        return ValidationResult(errors=tuple(errors))
