from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Package:
    path: Path
    content_id: str
    title_id: str
    title: str
    platform: str
    finalization: str
    content_type: str
    drm_type: int
    total_size: int
    file_count: int
    directory_count: int
    install_directory: str | None = None

    @property
    def is_debug(self) -> bool:
        return self.finalization.lower() == "debug"
