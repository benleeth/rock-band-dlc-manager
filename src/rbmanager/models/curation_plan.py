from dataclasses import dataclass
from pathlib import Path

from rbmanager.models.song import Song


@dataclass(frozen=True, slots=True)
class CurationPlan:
    source: Path
    dta_path: Path
    retained_songs: tuple[Song, ...]
    removed_songs: tuple[Song, ...]
    removed_directories: tuple[Path, ...]
    original_size: int
    removed_size: int

    @property
    def original_count(self) -> int:
        return len(self.retained_songs) + len(self.removed_songs)

    @property
    def retained_count(self) -> int:
        return len(self.retained_songs)

    @property
    def removed_count(self) -> int:
        return len(self.removed_songs)

    @property
    def estimated_size(self) -> int:
        return self.original_size - self.removed_size

    @property
    def savings_percentage(self) -> float:
        if self.original_size == 0:
            return 0.0

        return self.removed_size / self.original_size * 100
