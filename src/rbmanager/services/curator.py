import shutil
from collections.abc import Iterable, Iterator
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

    @staticmethod
    def _check_path(path: Path) -> None:
        if path.is_symlink() or path.is_junction():
            raise CurationError(f"Redirected path: {path}")

    @classmethod
    def _entries(cls, root: Path, skip: frozenset[Path] = frozenset()) -> Iterator[Path]:
        cls._check_path(root)
        for entry in root.iterdir():
            cls._check_path(entry)
            if entry in skip:
                continue
            if entry.is_dir():
                yield entry
                yield from cls._entries(entry, skip)
            elif entry.is_file():
                yield entry
            else:
                raise CurationError(f"Unsupported filesystem entry: {entry}")

    def find_dta(self, source: Path) -> Path:
        """Locate the package's song metadata document."""

        if not source.is_dir():
            raise NotADirectoryError(source)

        matches = [p for p in self._entries(source) if p.name == "songs.dta" and p.is_file()]

        if not matches:
            raise CurationError("No songs.dta file found")

        if len(matches) > 1:
            raise CurationError("Multiple songs.dta files found")

        return matches[0]

    @classmethod
    def directory_size(cls, path: Path) -> int:
        """Calculate the total size of files in a directory."""

        return sum(file.stat().st_size for file in cls._entries(path) if file.is_file())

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
            raise CurationError(f"Invalid asset path for {song.identifier}")

        songs_root = dta_path.parent.resolve()

        directory = songs_root.joinpath(*asset_path.parts[1:-1]).resolve()

        if directory == songs_root or not directory.is_relative_to(songs_root):
            raise CurationError(f"Unsafe asset path for {song.identifier}")

        if not directory.is_dir():
            raise CurationError(f"Missing asset directory for {song.identifier}: {directory}")

        return directory

    def plan(
        self,
        source: Path,
        selected_identifiers: Iterable[str],
    ) -> CurationPlan:
        """Determine which songs and assets should be retained."""

        self._check_path(source)
        source = source.resolve()
        dta_path = self.find_dta(source)
        document = self.parser.parse_document(dta_path)

        selected = set(selected_identifiers)
        available = {song.identifier for song in document.songs}

        if len(available) != len(document.songs):
            raise CurationError("Duplicate song identifiers")

        if not selected:
            raise CurationError("No songs selected")

        unknown = selected - available

        if unknown:
            raise CurationError(f"Unknown song identifiers: {', '.join(sorted(unknown))}")

        retained = tuple(song for song in document.songs if song.identifier in selected)

        removed = tuple(song for song in document.songs if song.identifier not in selected)

        retained_directories = {self.song_directory(dta_path, song) for song in retained}

        removed_directories = {self.song_directory(dta_path, song) for song in removed}

        removable = tuple(
            sorted(
                directory
                for directory in removed_directories
                if not any(
                    kept.is_relative_to(directory) or directory.is_relative_to(kept)
                    for kept in retained_directories
                )
            )
        )

        # Avoid counting nested directories more than once.
        removable = tuple(
            directory
            for directory in removable
            if not any(
                directory != other and directory.is_relative_to(other) for other in removable
            )
        )

        return CurationPlan(
            source=source,
            dta_path=dta_path,
            retained_songs=retained,
            removed_songs=removed,
            removed_directories=removable,
            original_size=self.directory_size(source),
            removed_size=sum(self.directory_size(directory) for directory in removable),
        )

    def curate(
        self,
        plan: CurationPlan,
        destination: Path,
    ) -> Path:
        """Create a curated copy of an extracted package."""

        self._check_path(destination)
        destination = destination.resolve()
        if destination.exists():
            raise FileExistsError(destination)

        selected = {song.identifier for song in plan.retained_songs}
        current = self.plan(plan.source, selected)
        if current != plan:
            raise CurationError("Curation plan changed. Review the selection again.")
        if destination.is_relative_to(current.source):
            raise CurationError("Destination cannot be inside the source directory")

        document = self.parser.parse_document(current.dta_path)
        filtered_bytes = self.writer.render(document, selected).encode(document.encoding)
        target_dta = destination / current.dta_path.relative_to(current.source)
        skip = frozenset((*current.removed_directories, current.dta_path))

        destination.mkdir(parents=True, exist_ok=False)
        try:
            for entry in self._entries(current.source, skip):
                target = destination / entry.relative_to(current.source)
                if entry.is_dir():
                    target.mkdir()
                else:
                    with entry.open("rb") as source_file, target.open("xb") as output:
                        shutil.copyfileobj(source_file, output, length=1024 * 1024)
                    if target.stat().st_size != entry.stat().st_size:
                        raise CurationError(f"Incomplete copy: {entry}")

            with target_dta.open("xb") as output:
                output.write(filtered_bytes)

            result = self.parser.parse_document(target_dta)

            if result.songs != current.retained_songs:
                raise CurationError("Curated metadata verification failed")

            for song in result.songs:
                self.song_directory(target_dta, song)

        except BaseException:
            shutil.rmtree(destination)
            raise

        return destination
