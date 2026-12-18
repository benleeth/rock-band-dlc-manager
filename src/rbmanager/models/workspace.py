from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Workspace:
    root: Path

    @property
    def identifier(self) -> str:
        return self.root.name

    @property
    def extracted(self) -> Path:
        return self.root / "extracted"

    @property
    def curated(self) -> Path:
        return self.root / "curated"

    @property
    def output(self) -> Path:
        return self.root / "output"
