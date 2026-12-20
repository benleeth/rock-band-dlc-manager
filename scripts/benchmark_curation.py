"""Run the eight RB1 curation scenarios in one temporary operation workspace."""

import argparse
import hashlib
import shutil
import sys
from pathlib import Path
from time import perf_counter

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.workspace_manager import WorkspaceManager


class TimedVerifier(CurationVerifier):
    def verify(self, extraction, plan):
        start = perf_counter()
        result = super().verify(extraction, plan)
        self.verification_seconds = perf_counter() - start
        return result


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def snapshot(root):
    return {
        path.relative_to(root): fingerprint(path) if path.is_file() else None
        for path in root.rglob("*")
    }


def memory():
    if sys.platform != "darwin" and not sys.platform.startswith("linux"):
        return "unavailable"
    import resource

    divisor = 1024**2 if sys.platform == "darwin" else 1024
    return f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor:.2f} MiB"


def scenarios(ids):
    return (
        ("First", ids[:1], 1),
        ("Last", ids[-1:], 1),
        ("First and last", ids[:1] + ids[-1:], 2),
        ("Alternating", ids[::2], 56),
        ("First half", ids[:55], 55),
        ("Except first", ids[1:], 110),
        ("Except last", ids[:-1], 110),
        ("All", ids, 111),
    )


def benchmark(manager, extraction):
    service = TimedVerifier(manager)
    ids = tuple(song.identifier for song in extraction.inspection.songs)
    if len(ids) != 111 or len(set(ids)) != 111:
        raise ValueError("This regression requires 111 distinct songs.")
    source = extraction.destination
    output = extraction.workspace.curated
    if output.exists() or output.is_symlink() or output.is_junction():
        raise FileExistsError(output)
    print("Hashing extracted files before curation...", flush=True)
    before = snapshot(source)
    original = extraction.bytes_written
    print(f"Extracted payload: {original:,} bytes")
    print(
        "Scenario              Keep  Drop   Output MiB    Saved   Plan s  Curate s  Verify s  Warn"
    )
    for label, selected, count in scenarios(ids):
        start = perf_counter()
        plan = service.plan(extraction, selected)
        planned = perf_counter()
        if (
            tuple(song.identifier for song in plan.retained_songs) != selected
            or plan.retained_count != count
            or plan.removed_count != 111 - count
            or plan.original_size != original
        ):
            raise RuntimeError(f"Incorrect plan for {label}")
        result = service.curate(extraction, plan)
        elapsed = perf_counter() - planned
        verified = service.verification_seconds
        actual = service.curator.directory_size(output)
        if count == 111 and snapshot(output) != before:
            raise RuntimeError("Keep-all output differs from the extraction")
        if count < 111 and actual >= original:
            raise RuntimeError(f"No storage savings for {label}")
        print(
            f"{label:21} {count:4} {111 - count:5} {actual / 1024**2:12.2f}"
            f" {1 - actual / original:8.2%} {planned - start:8.3f}"
            f" {elapsed - verified:9.3f} {verified:9.3f} {result.warning_count:5}",
            flush=True,
        )
        for warning in result.warnings:
            print(f"  {warning.code}: {warning.path}")
        shutil.rmtree(output)
    print("Checking extracted files after curation...", flush=True)
    if snapshot(source) != before:
        raise RuntimeError("Extraction changed during curation")
    print("Extracted tree and file hashes unchanged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("workspace/curation-benchmark"))
    args = parser.parse_args()
    if not args.source.is_file():
        parser.error("Expected an existing package file.")
    from rbmanager.services.package_extractor import PackageExtractor

    source = args.source.resolve(strict=True)
    manager = WorkspaceManager(args.workspace)
    manager.root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(manager.root).free < 2 * source.stat().st_size + 256 * 1024**2:
        parser.error("Insufficient free space for extraction and one curated copy.")
    started = perf_counter()
    print(f"Hashing source package: {source.name}", flush=True)
    digest = fingerprint(source)
    print("Extracting once...", flush=True)
    start = perf_counter()
    extraction = PackageExtractor(manager).extract(source)
    try:
        print(f"Extraction: {perf_counter() - start:.3f}s")
        benchmark(manager, extraction)
        if fingerprint(source) != digest:
            raise RuntimeError("Source package hash changed")
        print("Source package SHA-256 unchanged.")
    finally:
        manager.cleanup(extraction.workspace)
    if extraction.workspace.root.exists():
        raise RuntimeError("Workspace cleanup failed")
    print(f"Peak process memory: {memory()}")
    print(f"Total elapsed: {perf_counter() - started:.3f}s")
    print("PASS: 8/8 selections, source preservation and workspace cleanup")


if __name__ == "__main__":
    main()
