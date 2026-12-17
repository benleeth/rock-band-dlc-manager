from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PackageItem:
    name: str
    data_offset: int
    data_size: int
    flags: int

    @property
    def item_type(self) -> int:
        return self.flags & 0xFF

    @property
    def is_directory(self) -> bool:
        return self.item_type == 0x04

    @property
    def is_file(self) -> bool:
        return self.item_type in {0x02, 0x03}
