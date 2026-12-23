from collections.abc import Iterable
from pathlib import PurePosixPath

from rbmanager.models.package_item import PackageItem
from rbmanager.models.song import Song
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.companion_assets import companion_target
from rbmanager.services.dta_content_validator import DtaContentValidator


class SongAssetValidator:
    REQUIRED_SUFFIXES = (
        ".mogg",
        ".mid.edat",
    )

    def validate(
        self,
        songs: Iterable[Song],
        items: Iterable[PackageItem],
        dta_path: str,
    ) -> ValidationResult:
        errors: list[ValidationIssue] = []
        warnings: list[ValidationIssue] = []

        songs_root = PurePosixPath(dta_path).parent

        files = {item.name: item for item in items if item.is_file}

        song_bases: set[PurePosixPath] = set()
        referenced_assets: set[str] = set()

        for song in songs:
            if not DtaContentValidator.is_valid_asset_path(song.asset_path):
                errors.append(
                    ValidationIssue(
                        "invalid_song_asset_path",
                        f"Invalid asset path for {song.identifier}.",
                        song.asset_path,
                    ),
                )
                continue

            path = PurePosixPath(song.asset_path)

            base = songs_root.joinpath(*path.parts[1:])
            song_bases.add(base)

            for suffix in self.REQUIRED_SUFFIXES:
                expected = f"{base}{suffix}"

                referenced_assets.add(expected)

                item = files.get(expected)

                if item is None:
                    errors.append(
                        ValidationIssue(
                            "missing_required_song_asset",
                            (f"Required asset is missing for {song.identifier}."),
                            expected,
                        ),
                    )
                    continue

                if item.data_size <= 0:
                    errors.append(
                        ValidationIssue(
                            "empty_required_song_asset",
                            (f"Required asset is empty for {song.identifier}."),
                            expected,
                        ),
                    )

        for name in files:
            target = companion_target(name)
            if target is None:
                continue
            directory = PurePosixPath(name).parent.parent
            if directory / directory.name not in song_bases:
                errors.append(
                    ValidationIssue(
                        "unreferenced_companion", "Extra file does not match a declared song.", name
                    )
                )
            elif target not in files or files[target].data_size <= 0:
                errors.append(
                    ValidationIssue(
                        "missing_companion_target", f"Missing or empty PS3 asset: {target}", name
                    )
                )
            else:
                warnings.append(
                    ValidationIssue(
                        "extra_song_asset",
                        "Extra file will be preserved if this song is kept.",
                        name,
                    )
                )

        actual_assets = {
            name
            for name in files
            if PurePosixPath(name).is_relative_to(songs_root)
            and name.lower().endswith(self.REQUIRED_SUFFIXES)
        }

        unreferenced_assets = actual_assets - referenced_assets

        for name in sorted(unreferenced_assets):
            warnings.append(
                ValidationIssue(
                    "unreferenced_song_asset",
                    "Core asset is not directly referenced by a song.",
                    name,
                ),
            )

        return ValidationResult(
            errors=tuple(errors),
            warnings=tuple(warnings),
        )
