from dataclasses import dataclass
from pathlib import Path

from rbmanager.models.song import Song


@dataclass(frozen=True, slots=True)
class DtaDocument:
    source: Path
    encoding: str
    raw_content: str
    songs: tuple[Song, ...]

    @property
    def song_count(self) -> int:
        return len(self.songs)
