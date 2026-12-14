from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Song:
    identifier: str
    title: str
    artist: str
    asset_path: str
    raw_dta: str

    year: int | None = None
    genre: str | None = None
    album: str | None = None
    pack_name: str | None = None
