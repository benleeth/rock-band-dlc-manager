"""Rebuild and re-extract three selections per supported reference package."""

import argparse
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from benchmark_curation import fingerprint, memory, snapshot
from check_inventory_curation import EXTRA, PACKAGES, REJECT, RIVALS, check
from check_rb1_roundtrip import compare, expected_tree

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import ExtractionError, PackageExtractor
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.workspace_manager import WorkspaceManager


def warnings_for(name, songs):
    if name == RIVALS and any(s.asset_path.startswith("songs/hourofrats/") for s in songs):
        return [("unreferenced_song_asset", EXTRA)]
    return []


def check_warnings(validation, expected):
    actual = [(w.code, w.path) for w in validation.warnings]
    check(actual == expected, f"Warnings expected {expected}, got {actual}")


def exercise(manager, original, before, chosen, label):
    info = original.inspection
    selected = tuple(song.identifier for song in chosen)
    expected = before if label == "all" else expected_tree(original, before, set(selected))
    warnings = warnings_for(original.source.name, chosen)
    service = CurationVerifier(manager)
    plan = service.plan(original, selected)
    check(plan.retained_songs == chosen, "Selection changed")
    check_warnings(service.curate(original, plan), warnings)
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
            len(songs) == len({s.identifier for s in songs}) == PACKAGES[source.name],
            "Song count or identifiers changed",
        )
        check_warnings(info.validation, warnings_for(source.name, songs))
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
    args = parser.parse_args()
    paths = sorted(p for p in args.source.rglob("*") if p.is_file() and p.suffix.lower() == ".pkg")
    found = Counter(p.name for p in paths)
    expected = Counter([*PACKAGES, REJECT])
    if expected != found:
        parser.error(
            f"Missing {dict(expected - found)} | extra or duplicate {dict(found - expected)}"
        )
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
    for key, value in dict(
        accepted=22, rejected=1, songs=2101, items=19940, files=15672, builds=66
    ).items():
        print(f"{key}: {totals[key]:,}/{value:,}")
        if totals[key] != value:
            failures.append(f"Unexpected {key} count")
    if totals["seconds"]:
        speed = totals["bytes"] / 1024**2 / totals["seconds"]
        print(f"Aggregate build throughput: {speed:.2f} MiB/s")
    print(f"Elapsed: {(perf_counter() - start) / 60:.2f} min | peak RSS: {memory()}")
    if failures:
        raise SystemExit("FAILED\n" + "\n".join(failures))
    print("PASS 66/66 round trips, expected rejection, source hashes and cleanup")


if __name__ == "__main__":
    main()
