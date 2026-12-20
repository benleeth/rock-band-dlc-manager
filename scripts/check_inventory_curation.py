"""Run three validated selections per supported package in the reference inventory."""

import argparse
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from benchmark_curation import TimedVerifier, fingerprint, memory, snapshot

from rbmanager.services.workspace_manager import WorkspaceManager

REJECT = "UP0006-BLUS30050_00-RB1EXPORTCCF0099.pkg"
RIVALS = "RB4-to-RB2-RIVALS.pkg"
EXTRA = "USRDIR/RB4-to-RB2-RIVALS/songs/hourofrats/hourofrats2x.mid.edat"
PACKAGES = {
    **{
        f"RB1DLCPACK{i:02}OF10.pkg": n
        for i, n in enumerate((111, 129, 118, 130, 121, 126, 127, 124, 105, 90), 1)
    },
    **{f"RB3DLCPACK{i:02}OF05.pkg": n for i, n in enumerate((129, 129, 118, 128, 109), 1)},
    "TheBeatlesRockBand3.pkg": 82,
    "Rock-Band-Bltz-Export.pkg": 2,
    "LEGO-Rock-Band-Export.pkg": 45,
    "RB2-Rock-Band-2-Export.pkg": 84,
    "RB4-to-RB2-DISC.pkg": 65,
    RIVALS: 24,
    "RBVREXCLUSIVES-to-RB2.pkg": 5,
}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def exercise(manager, extraction, totals, identifiers):
    service = TimedVerifier(manager)
    name = extraction.source.name
    inspection = extraction.inspection
    songs = inspection.songs
    ids = tuple(song.identifier for song in songs)
    check(len(ids) == len(set(ids)) == PACKAGES[name], "Song inventory mismatch")
    identifiers.update(ids)
    totals[inspection.dta_encoding] += 1
    totals["songs"] += len(ids)
    totals["files"] += extraction.files_written
    totals["different stems"] += sum(s.identifier != s.asset_path.split("/")[-1] for s in songs)
    totals["empty pan"] += sum(
        i.is_file and i.name.endswith(".pan") and not i.data_size for i in inspection.items
    )
    before = snapshot(extraction.destination)
    output = extraction.workspace.curated
    for label, selection in (("first", ids[:1]), ("alternating", ids[1::2]), ("all", ids)):
        start = perf_counter()
        plan = service.plan(extraction, selection)
        check(tuple(s.identifier for s in plan.retained_songs) == selection, "Selection mismatch")
        result = service.curate(extraction, plan)
        elapsed = perf_counter() - start
        actual = [(w.code, w.path) for w in result.warnings]
        expected = []
        if name == RIVALS and any(
            s.asset_path.startswith("songs/hourofrats/") for s in plan.retained_songs
        ):
            expected.append(("unreferenced_song_asset", EXTRA))
        check(actual == expected, f"{label} warnings: expected {expected}, got {actual}")
        if label == "all":
            check(snapshot(output) == before, "Keep-all output changed")
        size = service.curator.directory_size(output)
        shutil.rmtree(output)
        totals["selections"] += 1
        totals["expected warnings"] += len(actual)
        print(
            f"  PASS {label:12} {len(selection):3}/{len(ids)} songs | "
            f"{size / 1024**2:8.2f} MiB | {elapsed:.3f}s | warnings={len(actual)}"
        )
    check(snapshot(extraction.destination) == before, "Extracted tree changed")


def run(paths, manager, extractor, rejection):
    totals = Counter()
    identifiers = Counter()
    for index, source in enumerate(paths, 1):
        print(f"[{index}/{len(paths)}] {source.name}", flush=True)
        check(
            shutil.disk_usage(manager.root).free >= 2 * source.stat().st_size + 256 * 1024**2,
            "Insufficient workspace space",
        )
        digest = fingerprint(source)
        try:
            extraction = extractor.extract(source)
        except rejection as exc:
            if source.name != REJECT or "unexpected_location" not in str(exc):
                raise
            totals["expected rejections"] += 1
            print("  PASS expected unexpected_location rejection")
        else:
            try:
                check(source.name != REJECT, "License package unexpectedly accepted")
                exercise(manager, extraction, totals, identifiers)
                totals["accepted"] += 1
            finally:
                manager.cleanup(extraction.workspace)
        check(not any(manager.root.iterdir()), "Workspace cleanup failed")
        check(fingerprint(source) == digest, "Source package changed")

    repeated = {key: n for key, n in identifiers.items() if n > 1}
    print("\nINVENTORY SUMMARY")
    for key, value in sorted(totals.items()):
        print(f"{key}: {value:,}")
    print(f"Repeated identifiers: {repeated}")
    print(f"Peak process memory: {memory()}")
    expected = {
        "accepted": 22,
        "expected rejections": 1,
        "songs": 2101,
        "files": 15672,
        "selections": 66,
        "cp1252": 15,
        "utf-8": 7,
        "different stems": 84,
        "empty pan": 94,
    }
    for key, value in expected.items():
        check(totals[key] == value, f"{key}: expected {value}, got {totals[key]}")
    check(
        repeated == dict.fromkeys(("bathwater", "exgirlfriend", "testify_srv"), 2),
        "Cross-package identifier inventory changed",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args()
    paths = sorted(p for p in args.source.rglob("*") if p.is_file() and p.suffix.lower() == ".pkg")
    expected = set(PACKAGES) | {REJECT}
    if Counter(p.name for p in paths) != Counter(sorted(expected)):
        parser.error(
            f"Expected exactly 23 reference packages. Found {len(paths)}. "
            f"Missing: {sorted(expected - {p.name for p in paths})}"
        )

    from rbmanager.services.package_extractor import ExtractionError, PackageExtractor

    start = perf_counter()
    args.workspace.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.workspace, prefix="inventory-") as root:
        manager = WorkspaceManager(Path(root))
        run(paths, manager, PackageExtractor(manager), ExtractionError)
    print(f"PASS: 66/66 selections and cleanup in {perf_counter() - start:.2f}s")


if __name__ == "__main__":
    main()
