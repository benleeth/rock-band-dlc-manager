"""Rebuild and re-extract three selections per package in the 31-pack catalog."""

import argparse
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from benchmark_curation import fingerprint, memory, snapshot
from check_inventory_curation import PACKAGES, REJECT, check
from check_rb1_roundtrip import compare, expected_tree

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import ExtractionError, PackageExtractor
from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.workspace_manager import WorkspaceManager
from rbmanager.vendor.pykg import engine

BEATLES = "The-Beatles-Rock-Band-DLC.pkg"
EXPANDED = {
    **PACKAGES,
    **{
        f"RB4-to-RB2-DLC-{i}.pkg": count
        for i, count in enumerate((None, 112, 82, 163, 161, 161), 1)
    },
    BEATLES: None,
    "LaneBreakers2025_1x.pkg": 54,
    "LostRBDLC.pkg": 7,
}
ASSET_WARNINGS = {"extra_song_asset", "unreferenced_song_asset"}
FILE_WARNINGS = ASSET_WARNINGS | {"unverified_mogg", "pan_space_placeholder"}


def warnings_for(info, expected, *, curated=False):
    warnings = []
    for w in info.validation.warnings:
        if w.code in FILE_WARNINGS:
            if Path(w.path) in expected and (not curated or w.code in ASSET_WARNINGS):
                warnings.append((w.code, w.path))
        elif w.code == "additional_metadata_bytes":
            if not curated:
                warnings.append((w.code, w.path))
        else:
            raise RuntimeError(f"Unreviewed warning: {w}")
    return warnings


def preflight(paths):
    inspector = PackageInspector()
    songs = warned = 0
    failures = []
    for path in paths:
        try:
            with path.open("rb") as stream:
                info = inspector.inspect(stream)
            if path.name == REJECT:
                check(
                    [(e.code, e.path) for e in info.validation.errors]
                    == [("unexpected_location", "USRDIR/CCF0099/license/rb1_export.txt.edat")],
                    "Unexpected license result",
                )
                print(f"EXPECTED REJECTION {path.name}")
                continue
            check(info.is_valid, str(info.validation.errors))
            check(
                info.header["release_type"] == engine.PKG_RELEASE_TYPE_DEBUG,
                "Unsupported build template (inspection only)",
            )
            check(info.song_count >= 2, "Need at least two songs")
            count = EXPANDED[path.name]
            check(count is None or count == info.song_count, "Song count changed")
            if path.name == BEATLES:
                check(info.sfo.title_id == "BLUS30282", "Beatles target changed")
            expected = {Path(i.name) for i in info.items if i.is_file}
            check_warnings(info.validation, warnings_for(info, expected))
            songs += info.song_count
            warned += bool(info.validation.warnings)
            print(f"READY {path.name} | {info.song_count} songs | {info.sfo.title_id}")
            for warning in info.validation.warnings:
                print(f"  {warning.code} {warning.path or warning.message}")
        except Exception as exc:
            failures.append(f"{path.name}: {exc}")
    if failures:
        raise SystemExit("Preflight failed before extraction.\n" + "\n".join(failures))
    if (songs, warned) != (2983, 6):
        raise SystemExit(f"Expected 2983 songs and 6 warned packages, got {songs} and {warned}")
    print("Preflight passed | 31 buildable packages | 2983 songs | 1 expected rejection")


def check_warnings(validation, expected):
    actual = [(w.code, w.path) for w in validation.warnings]
    check(Counter(actual) == Counter(expected), f"Warnings expected {expected}, got {actual}")


def exercise(manager, original, before, chosen, label):
    info = original.inspection
    selected = tuple(song.identifier for song in chosen)
    expected = before if label == "all" else expected_tree(original, before, set(selected))
    warnings = warnings_for(info, expected)
    service = CurationVerifier(manager)
    plan = service.plan(original, selected)
    check(plan.retained_songs == chosen, "Selection changed")
    check_warnings(service.curate(original, plan), warnings_for(info, expected, curated=True))
    prepared = PrepackagingValidator(manager).prepare(original, plan)
    start = perf_counter()
    output = PackageBuilder(manager).build(prepared)
    elapsed = perf_counter() - start
    size = output.stat().st_size
    rebuilt = PackageExtractor(manager).extract(output)
    try:
        result = rebuilt.inspection
        check(result.songs == chosen, "Song metadata or ordering changed")
        check(result.sfo == info.sfo, "PARAM.SFO changed")
        check(result.dta_path == info.dta_path, "DTA location changed")
        for key in ("content_id", "release_type", "package_type"):
            check(result.header[key] == info.header[key], f"Header mismatch: {key}")
        check_warnings(result.validation, warnings)
        compare(expected, snapshot(rebuilt.destination))
        print(
            f"  PASS {label:12} {len(chosen):3} songs | {rebuilt.files_written:5} files | "
            f"build {elapsed:.3f}s | {size / 1024**2 / elapsed:.2f} MiB/s | "
            f"warnings={len(warnings)}",
            flush=True,
        )
    finally:
        manager.cleanup(rebuilt.workspace)
    output.unlink()
    shutil.rmtree(original.workspace.curated)
    return size, elapsed


def run_one(manager, source):
    extractor = PackageExtractor(manager)
    try:
        original = extractor.extract(source)
    except ExtractionError as exc:
        if source.name != REJECT or "unexpected_location:" not in str(exc):
            raise
        with source.open("rb") as stream:
            issues = extractor.inspector.inspect(stream).validation.errors
        check(
            [(issue.code, issue.path) for issue in issues]
            == [("unexpected_location", "USRDIR/CCF0099/license/rb1_export.txt.edat")],
            f"Unexpected rejection details: {issues}",
        )
        print(f"  EXPECTED REJECTION {exc}")
        return Counter(rejected=1)
    try:
        check(source.name != REJECT, "License package unexpectedly accepted")
        info = original.inspection
        songs = info.songs
        check(
            len(songs)
            == len({s.identifier for s in songs})
            == (EXPANDED[source.name] or len(songs)),
            "Song count or identifiers changed",
        )
        before = snapshot(original.destination)
        totals = Counter(
            accepted=1, songs=len(songs), items=info.item_count, files=original.files_written
        )
        for label, chosen in (("first", songs[:1]), ("alternating", songs[1::2]), ("all", songs)):
            print(f"  Checking {label}...", flush=True)
            size, seconds = exercise(manager, original, before, chosen, label)
            totals["builds"] += 1
            totals["bytes"] += size
            totals["seconds"] += seconds
            compare(before, snapshot(original.destination))
        return totals
    finally:
        manager.cleanup(original.workspace)


def checked_run(source, workspace):
    required = 4 * source.stat().st_size + 512 * 1024**2
    check(shutil.disk_usage(workspace).free >= required, f"Need {required / 1024**3:.2f} GiB")
    baseline = fingerprint(source)
    try:
        with tempfile.TemporaryDirectory(dir=workspace, prefix="roundtrip-") as root:
            result = run_one(WorkspaceManager(Path(root)), source)
            check(not any(Path(root).iterdir()), "Workspace cleanup failed")
            return result
    finally:
        check(fingerprint(source) == baseline, "Source package changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("--preflight", action="store_true", help="Inspect without building")
    args = parser.parse_args()
    paths = sorted(p for p in args.source.rglob("*") if p.is_file() and p.suffix.lower() == ".pkg")
    found = Counter(p.name for p in paths)
    expected = Counter([*EXPANDED, REJECT])
    if expected != found:
        parser.error(
            f"Missing {dict(expected - found)} | extra or duplicate {dict(found - expected)}"
        )
    preflight(paths)
    if args.preflight:
        return
    args.workspace.mkdir(parents=True, exist_ok=True)
    totals = Counter()
    failures = []
    start = perf_counter()
    for index, path in enumerate(paths, 1):
        print(f"[{index}/{len(paths)}] {path.name}", flush=True)
        try:
            totals.update(checked_run(path, args.workspace))
        except Exception as exc:
            failures.append(f"{path.name}: {type(exc).__name__}: {exc}")
            print(f"  FAIL {failures[-1]}", flush=True)
    print("\nREFERENCE INVENTORY | completed packages only")
    for key, value in dict(accepted=31, rejected=1, songs=2983, builds=93).items():
        print(f"{key}: {totals[key]:,}/{value:,}")
        if totals[key] != value:
            failures.append(f"Unexpected {key} count")
    print(f"Source items: {totals['items']:,} | files: {totals['files']:,}")
    if totals["seconds"]:
        speed = totals["bytes"] / 1024**2 / totals["seconds"]
        print(f"Aggregate build throughput: {speed:.2f} MiB/s")
    print(f"Elapsed: {(perf_counter() - start) / 60:.2f} min | peak RSS: {memory()}")
    if failures:
        raise SystemExit("FAILED\n" + "\n".join(failures))
    print("PASS 93/93 round trips, expected rejection, source hashes and cleanup")


if __name__ == "__main__":
    main()
