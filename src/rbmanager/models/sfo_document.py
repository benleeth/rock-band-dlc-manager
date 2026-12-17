from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SfoDocument:
    version: int
    fields: Mapping[str, str | int]

    @property
    def title(self) -> str | None:
        value = self.fields.get("TITLE")
        return value if isinstance(value, str) else None

    @property
    def title_id(self) -> str | None:
        value = self.fields.get("TITLE_ID")
        return value if isinstance(value, str) else None

    @property
    def category(self) -> str | None:
        value = self.fields.get("CATEGORY")
        return value if isinstance(value, str) else None

    @property
    def entry_count(self) -> int:
        return len(self.fields)
