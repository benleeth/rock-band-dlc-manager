from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from rbmanager.models.package_item import PackageItem
from rbmanager.models.sfo_document import SfoDocument
from rbmanager.models.song import Song
from rbmanager.models.validation_result import ValidationResult


@dataclass(frozen=True, slots=True)
class PackageInspectionResult:
    validation: ValidationResult
    items: tuple[PackageItem, ...] = ()
    header: Mapping | None = None
    sfo: SfoDocument | None = None
    songs: tuple[Song, ...] = ()
    dta_path: str | None = None
    dta_encoding: str | None = None

    @property
    def song_warnings(self) -> dict[str, str]:
        paths = {w.path: w.message for w in self.validation.warnings if w.code == "unverified_mogg"}
        if not paths or not self.dta_path:
            return {}
        root = PurePosixPath(self.dta_path).parent.parent
        return {
            s.identifier: paths[path]
            for s in self.songs
            if (path := str(root / (s.asset_path + ".mogg"))) in paths
        }

    @property
    def is_valid(self) -> bool:
        return self.validation.is_valid

    @property
    def item_count(self) -> int:
        return len(self.items)

    @property
    def song_count(self) -> int:
        return len(self.songs)
