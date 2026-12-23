"""A replaceable local index. Only a fresh inspection can open a package."""

import json
import os
from collections import Counter
from concurrent.futures import CancelledError
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.selection_store import selection_key
from rbmanager.services.source_identity import SourceIdentityService


def inspect_file(path):
    identity = SourceIdentityService()
    path = path.resolve(strict=True)
    before = identity.capture_path(path)
    with path.open("rb") as stream:
        identity.verify(stream, before)
        result = PackageInspector().inspect(stream)
        identity.verify(stream, before)
        identity.verify_path(path, before)
    return result


@dataclass(frozen=True)
class Entry:
    key: str
    path: str
    identifier: str
    title: str
    artist: str
    album: str
    genre: str
    year: str
    warning: str = ""


@dataclass
class Catalog:
    root: str
    entries: list[Entry]
    notes: list[str]
    packages: list[dict] = field(default_factory=list)

    def report(self):
        counts = Counter(p["status"] for p in self.packages)
        codes = Counter(i["code"] for p in self.packages for i in p["issues"])
        return {
            "schema": 1,
            "scanned": len(self.packages),
            "indexed": counts["accepted"] + counts["warned"],
            "indexed_songs": len(self.entries),
            "counts": {
                k: counts[k] for k in ("accepted", "warned", "rejected", "skipped", "failed")
            },
            "issue_counts": dict(codes.most_common()),
            "packages": self.packages,
        }

    def export_report(self, path):
        if not self.packages or path.suffix.lower() != ".json":
            raise ValueError("Scan a folder and choose a new JSON filename.")
        with path.open("x", encoding="utf-8") as stream:
            json.dump(self.report(), stream, indent=2, ensure_ascii=False)
            stream.write("\n")

    def duplicates(self):
        counts = Counter(row.identifier for row in self.entries)
        return {key for key, count in counts.items() if count > 1}

    def save(self, store):
        data = json.dumps(asdict(self))
        with closing(store._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS catalog (id INTEGER PRIMARY KEY, data TEXT)")
            db.execute("INSERT OR REPLACE INTO catalog VALUES (1, ?)", (data,))

    @classmethod
    def load(cls, store):
        with closing(store._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='catalog'").fetchone():
                return cls("", [], [])
            record = db.execute("SELECT data FROM catalog WHERE id=1").fetchone()
        if not record:
            return cls("", [], [])
        obj = json.loads(record[0])
        return cls(
            obj["root"],
            [Entry(**item) for item in obj["entries"]],
            obj["notes"],
            obj.get("packages", []),
        )


def scan(root, cancel, progress):
    root = root.resolve(strict=True)
    paths = []
    notes = []
    packages = []

    def check():
        if cancel.is_set():
            raise CancelledError()

    def failed(exc):
        raise exc

    for folder, dirs, files in os.walk(root, onerror=failed):
        check()
        base = Path(folder)
        dirs[:] = [d for d in dirs if not (base / d).is_symlink() and not (base / d).is_junction()]
        for name in files:
            path = base / name
            if path.suffix.lower() == ".pkg" and not path.is_symlink() and path.is_file():
                paths.append(path)
    entries = []
    seen = {}
    for index, path in enumerate(sorted(paths), 1):
        check()
        relative = path.relative_to(root).as_posix()
        progress(f"{index}/{len(paths)}   {relative}")
        issues = []
        record = {"package": relative, "status": "failed", "issues": issues}
        packages.append(record)
        try:
            info = inspect_file(path)
            for severity, group in (
                ("error", info.validation.errors),
                ("warning", info.validation.warnings),
            ):
                for issue in group:
                    issues.append(
                        {
                            "severity": severity,
                            "code": issue.code,
                            "message": issue.message,
                            "path": issue.path,
                        }
                    )
            if info.sfo:
                record["title_id"] = info.sfo.title_id
            if not info.is_valid:
                record["status"] = "rejected"
                notes.append(f"{relative} — {info.validation.errors[0].message}")
                continue
            record["songs"] = len(info.songs)
            record["encoding"] = info.dta_encoding
            key = selection_key(info)
            if key in seen:
                record.update(status="skipped", matches=seen[key])
                notes.append(f"{relative} — same selection metadata as {seen[key]}")
                continue
            risks = info.song_warnings
            rows = [
                Entry(
                    key,
                    str(path),
                    s.identifier,
                    s.title,
                    s.artist,
                    s.album or "",
                    s.genre or "",
                    str(s.year or ""),
                    risks.get(s.identifier, ""),
                )
                for s in info.songs
            ]
            record["status"] = "warned" if issues else "accepted"
            entries.extend(rows)
            seen[key] = relative
            for issue in info.validation.warnings:
                notes.append(f"{relative} — {issue.message} {issue.path or ''}")
        except Exception as exc:
            message = str(exc).replace(str(path), relative).replace(str(root), "<root>")
            if isinstance(exc, OSError):
                message = exc.strerror or "Unable to read package"
            record["status"] = "failed"
            issues.append(
                {"severity": "error", "code": type(exc).__name__, "message": message, "path": None}
            )
            notes.append(f"{relative} — {message}")
    check()
    if not packages:
        raise ValueError("No .pkg files found.")
    return Catalog(str(root), entries, notes, packages)
