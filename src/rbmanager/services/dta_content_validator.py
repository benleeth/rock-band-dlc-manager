import unicodedata
from collections.abc import Iterable

from rbmanager.models.song import Song
from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.package_validator import PackageValidator


class DtaContentValidator:
    REQUIRED_PATH_DEPTH = 3

    @staticmethod
    def canonical_identifier(identifier: str) -> str:
        return unicodedata.normalize(
            "NFC",
            identifier,
        ).casefold()

    @classmethod
    def is_valid_identifier(cls, identifier: str) -> bool:
        if not identifier or not identifier.strip():
            return False

        if any(
            character.isspace() or unicodedata.category(character) == "Cc"
            for character in identifier
        ):
            return False

        if any(character in identifier for character in ("/", "\\", "(", ")", '"', "'", ";")):
            return False

        return identifier not in {".", ".."}

    @classmethod
    def is_valid_asset_path(cls, asset_path: str) -> bool:
        if not PackageValidator.is_safe_path(asset_path):
            return False

        parts = asset_path.split("/")

        return len(parts) == cls.REQUIRED_PATH_DEPTH and parts[0] == "songs"

    def validate(
        self,
        songs: Iterable[Song],
    ) -> ValidationResult:
        songs = tuple(songs)

        if not songs:
            return ValidationResult(
                errors=(
                    ValidationIssue(
                        "empty_song_collection",
                        "DTA contains no song definitions.",
                        "songs.dta",
                    ),
                ),
            )

        errors: list[ValidationIssue] = []
        identifiers: set[str] = set()

        for song in songs:
            if not self.is_valid_identifier(song.identifier):
                errors.append(
                    ValidationIssue(
                        "invalid_song_identifier",
                        f"Invalid song identifier: {song.identifier!r}",
                        "songs.dta",
                    ),
                )
            else:
                identifier = self.canonical_identifier(song.identifier)

                if identifier in identifiers:
                    errors.append(
                        ValidationIssue(
                            "duplicate_song_identifier",
                            f"Duplicate song identifier: {song.identifier}",
                            "songs.dta",
                        ),
                    )

                identifiers.add(identifier)

            if not song.title.strip():
                errors.append(
                    ValidationIssue(
                        "empty_song_title",
                        f"Song has no title: {song.identifier}",
                        "songs.dta",
                    ),
                )

            if not song.artist.strip():
                errors.append(
                    ValidationIssue(
                        "empty_song_artist",
                        f"Song has no artist: {song.identifier}",
                        "songs.dta",
                    ),
                )

            if not self.is_valid_asset_path(song.asset_path):
                errors.append(
                    ValidationIssue(
                        "invalid_song_asset_path",
                        f"Invalid asset path for {song.identifier}.",
                        song.asset_path,
                    ),
                )

        return ValidationResult(errors=tuple(errors))
