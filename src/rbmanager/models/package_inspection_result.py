from collections.abc import Mapping
from dataclasses import dataclass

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
    def is_valid(self) -> bool:
        return self.validation.is_valid

    @property
    def item_count(self) -> int:
        return len(self.items)

    @property
    def song_count(self) -> int:
        return len(self.songs)
