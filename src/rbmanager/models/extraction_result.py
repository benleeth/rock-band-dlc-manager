from dataclasses import dataclass
from pathlib import Path

from rbmanager.models.package_inspection_result import (
    PackageInspectionResult,
)
from rbmanager.models.source_identity import SourceIdentity
from rbmanager.models.workspace import Workspace


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    source: Path
    source_identity: SourceIdentity
    workspace: Workspace
    inspection: PackageInspectionResult
    files_written: int
    directories_created: int
    bytes_written: int

    @property
    def destination(self) -> Path:
        return self.workspace.extracted

    @property
    def song_count(self) -> int:
        return self.inspection.song_count
