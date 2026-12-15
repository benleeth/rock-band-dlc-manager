import shutil
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from rbmanager.models.curation_plan import CurationPlan
from rbmanager.models.song import Song
from rbmanager.parsers.dta import DtaParser
from rbmanager.services.dta_writer import DtaWriter


class CurationError(RuntimeError):
    """Raised when a package cannot be safely curated."""


class PackageCurator:
    def __init__(self) -> None:
        self.parser = DtaParser()
        self.writer = DtaWriter()

    def find_dta(self, source: Path) -> Path:
        """Locate the package's song metadata document."""

        if not source.is_dir():
            raise NotADirectoryError(source)

        matches = sorted(source.rglob("songs.dta"))

        if not matches:
            raise CurationError("No songs.dta file found")

        if len(matches) > 1:
            raise CurationError("Multiple songs.dta files found")

        return matches[0]

    @staticmethod
    def directory_size(path: Path) -> int:
        """Calculate the total size of files in a directory."""

        return sum(
            file.stat().st_size
            for file in path.rglob("*")
            if file.is_file()
        )

    @staticmethod
    def song_directory(dta_path: Path, song: Song) -> Path:
        """Resolve the directory containing a song's assets."""

        asset_path = PurePosixPath(song.asset_path)

        if (
            asset_path.is_absolute()
            or ".." in asset_path.parts
            or "\\" in song.asset_path
            or len(asset_path.parts) < 3
            or asset_path.parts[0] != "songs"
        ):
            raise CurationError(
                f"Invalid asset path for {song.identifier}"
            )

        songs_root = dta_path.parent.resolve()

        directory = songs_root.joinpath(
            *asset_path.parts[1:-1]
        ).resolve()

        if (
            directory == songs_root
            or not directory.is_relative_to(songs_root)
        ):
            raise CurationError(
                f"Unsafe asset path for {song.identifier}"
            )

        if not directory.is_dir():
            raise CurationError(
                f"Missing asset directory for {song.identifier}: "
                f"{directory}"
            )

        return directory

    def plan(
        self,
        source: Path,
        selected_identifiers: Iterable[str],
    ) -> CurationPlan:
        """Determine which songs and assets should be retained."""

        source = source.resolve()
        dta_path = self.find_dta(source)
        document = self.parser.parse_document(dta_path)

        selected = set(selected_identifiers)
        available = {song.identifier for song in document.songs}

        if not selected:
            raise CurationError("No songs selected")

        unknown = selected - available

        if unknown:
            raise CurationError(
                f"Unknown song identifiers: {', '.join(sorted(unknown))}"
            )

        retained = tuple(
            song
            for song in document.songs
            if song.identifier in selected
        )

        removed = tuple(
            song
            for song in document.songs
            if song.identifier not in selected
        )

        retained_directories = {
            self.song_directory(dta_path, song)
            for song in retained
        }

        removed_directories = {
            self.song_directory(dta_path, song)
            for song in removed
        }

        removable = tuple(
            sorted(
                directory
                for directory in removed_directories
                if not any(
                    kept.is_relative_to(directory)
                    or directory.is_relative_to(kept)
                    for kept in retained_directories
                )
            )
        )

        # Avoid counting nested directories more than once.
        removable = tuple(
            directory
            for directory in removable
            if not any(
                directory != other
                and directory.is_relative_to(other)
                for other in removable
            )
        )

        return CurationPlan(
            source=source,
            dta_path=dta_path,
            retained_songs=retained,
            removed_songs=removed,
            removed_directories=removable,
            original_size=self.directory_size(source),
            removed_size=sum(
                self.directory_size(directory)
                for directory in removable
            ),
        )

    def curate(
        self,
        plan: CurationPlan,
        destination: Path,
    ) -> Path:
        """Create a curated copy of an extracted package."""

        destination = destination.resolve()

        if destination.exists():
            raise FileExistsError(destination)

        if destination.is_relative_to(plan.source):
            raise CurationError(
                "Destination cannot be inside the source directory"
            )

        destination.parent.mkdir(parents=True, exist_ok=True)

        document = self.parser.parse_document(plan.dta_path)

        selected = {
            song.identifier
            for song in plan.retained_songs
        }

        # Recalculate the plan before modifying any files.
        plan = self.plan(plan.source, selected)

        filtered_content = self.writer.render(document, selected)
        filtered_bytes = filtered_content.encode(document.encoding)

        shutil.copytree(plan.source, destination)

        try:
            for directory in plan.removed_directories:
                relative = directory.relative_to(plan.source)
                target = destination / relative

                if not target.resolve().is_relative_to(destination):
                    raise CurationError(
                        f"Unsafe removal target: {target}"
                    )

                if target.is_dir():
                    shutil.rmtree(target)

            relative_dta = plan.dta_path.relative_to(plan.source)
            target_dta = destination / relative_dta

            target_dta.write_bytes(filtered_bytes)

            result = self.parser.parse_document(target_dta)

            if {song.identifier for song in result.songs} != selected:
                raise CurationError(
                    "Curated metadata verification failed"
                )

            original_blocks = {
                song.identifier: song.raw_dta
                for song in plan.retained_songs
            }

            for song in result.songs:
                if song.raw_dta != original_blocks[song.identifier]:
                    raise CurationError(
                        f"Metadata changed for {song.identifier}"
                    )

                self.song_directory(target_dta, song)

        except Exception:
            shutil.rmtree(destination)
            raise

        return destination
