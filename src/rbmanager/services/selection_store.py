"""Local selection preferences keyed by inspected package metadata."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def selection_key(info):
    # Moving a package preserves preferences. A curated subset has a different key.
    metadata = [
        info.header["content_id"],
        info.sfo.title_id,
        info.dta_path,
        [(s.identifier, s.asset_path, s.raw_dta) for s in info.songs],
    ]
    if warnings := info.song_warnings:
        metadata.append(sorted(warnings))
    return hashlib.sha256(json.dumps(metadata).encode()).hexdigest()


def imported_ids(original, curated):
    if not curated.is_valid or not curated.songs:
        raise ValueError("Choose a valid curated package.")
    songs = {song.identifier: song for song in original.songs}
    if (
        original.header["content_id"] != curated.header["content_id"]
        or original.sfo.title_id != curated.sfo.title_id
        or original.dta_path != curated.dta_path
        or any(songs.get(song.identifier) != song for song in curated.songs)
    ):
        raise ValueError("This selection does not match the open package.")
    return {song.identifier for song in curated.songs}


class SelectionStore:
    def __init__(self, path: Path):
        self.path = path

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.path, timeout=0.2)

    @staticmethod
    def _setup(db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS selections (key TEXT PRIMARY KEY, ids TEXT NOT NULL)"
        )

    def load(self, key, available):
        with closing(self._connect()) as db, db:
            self._setup(db)
            row = db.execute("SELECT ids FROM selections WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        ids = json.loads(row[0])
        if not isinstance(ids, list) or not all(isinstance(i, str) and i in available for i in ids):
            raise ValueError("Unknown song in saved selection")
        return set(ids)

    def save(self, key, ids):
        self.save_many({key: ids})

    def save_many(self, selections):
        with closing(self._connect()) as db, db:
            self._setup(db)
            db.executemany(
                "INSERT OR REPLACE INTO selections VALUES (?, ?)",
                [(key, json.dumps(ids)) for key, ids in selections.items()],
            )
