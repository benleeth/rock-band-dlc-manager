"""Benchmark three independent round trips on the 111-song RB1 pack."""

import argparse
import hashlib
import shutil
import tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from benchmark_curation import fingerprint, memory, snapshot

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.workspace_manager import WorkspaceManager
from rbmanager.vendor.pykg import engine


def expected_tree(original, before, selected):
    inspection = original.inspection
    dta = Path(inspection.dta_path)
    data = (original.destination / dta).read_bytes()
    folders = set()
    removed = set()
    for song in inspection.songs:
        folder = dta.parent / song.asset_path.split("/")[1]
        if folder in folders:
            raise ValueError("This benchmark expects one folder per song")
        folders.add(folder)
        if song.identifier not in selected:
            removed.add(folder)
            block = song.raw_dta.encode(inspection.dta_encoding)
            if data.count(block) != 1:
                raise ValueError(f"Ambiguous song block: {song.identifier}")
            data = data.replace(block, b"", 1)
    expected = {
        p: value
        for p, value in before.items()
        if p not in removed and removed.isdisjoint(p.parents)
    }
    expected[dta] = hashlib.sha256(data).digest()
    return expected


def compare(expected, actual):
    for name in sorted(expected.keys() | actual.keys()):
        if name not in expected or name not in actual or expected[name] != actual[name]:
            raise RuntimeError(f"Tree or SHA-256 mismatch: {name}")


def exercise(manager, source, label, selection, count):
    print(f"\n{label} | retaining {count} songs", flush=True)
    extractor = PackageExtractor(manager)
    started = perf_counter()
    original = extractor.extract(source)
    try:
        print(f"Extraction: {perf_counter() - started:.3f}s")
        songs = original.inspection.songs
        chosen = songs[selection]
        if len(songs) != 111 or len(chosen) != count:
            raise ValueError("Expected the 111-song RB1 package")
        selected = {song.identifier for song in chosen}
        before = snapshot(original.destination)
        expected = expected_tree(original, before, selected)
        start = perf_counter()
        curator = CurationVerifier(manager)
        plan = curator.plan(original, selected)
        curator.curate(original, plan)
        prepared = PrepackagingValidator(manager).prepare(original, plan)
        print(f"Curation and preparation: {perf_counter() - start:.3f}s", flush=True)
        writer = engine.repack_pkg
        seconds = 0.0

        def timed_write(*args, **kwargs):
            nonlocal seconds
            tick = perf_counter()
            writer(*args, **kwargs)
            seconds += perf_counter() - tick

        builder = PackageBuilder(manager)
        with patch.object(engine, "repack_pkg", timed_write):
            start = perf_counter()
            output = builder.build(prepared)
            elapsed = perf_counter() - start
        size = output.stat().st_size
        print(f"Output: {size:,} bytes | savings: {1 - size / source.stat().st_size:.2%}")
        print(f"Writer: {seconds:.3f}s | {size / 1024**2 / seconds:.2f} MiB/s")
        print(f"Other build work including verification: {elapsed - seconds:.3f}s")
        print(f"Total build: {elapsed:.3f}s | {size / 1024**2 / elapsed:.2f} MiB/s", flush=True)
        start = perf_counter()
        rebuilt = extractor.extract(output)
        try:
            if rebuilt.inspection.songs != chosen:
                raise RuntimeError("Rebuilt song metadata or order mismatch")
            if rebuilt.inspection.header["content_id"] != original.inspection.header["content_id"]:
                raise RuntimeError("Content ID mismatch")
            compare(expected, snapshot(rebuilt.destination))
            compare(before, snapshot(original.destination))
            for issue in rebuilt.inspection.validation.warnings:
                print(f"WARNING {issue.code} {issue.path}")
            print(f"Re-extraction and tree checks: {perf_counter() - start:.3f}s")
            print(f"PASS {rebuilt.files_written:,} files | process peak RSS {memory()}")
        finally:
            manager.cleanup(rebuilt.workspace)
    finally:
        manager.cleanup(original.workspace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    args.workspace.mkdir(parents=True, exist_ok=True)
    required = 4 * source.stat().st_size + 512 * 1024**2
    if shutil.disk_usage(args.workspace).free < required:
        parser.error(f"Allow approximately {required / 1024**3:.2f} GiB of free workspace space")
    started = perf_counter()
    print(f"{source.name} | {source.stat().st_size:,} bytes")
    baseline = fingerprint(source)
    with tempfile.TemporaryDirectory(dir=args.workspace) as temp:
        manager = WorkspaceManager(Path(temp))
        for label, selection, count in (
            ("First", slice(1), 1),
            ("Alternating", slice(None, None, 2), 56),
            ("All", slice(None), 111),
        ):
            exercise(manager, source, label, selection, count)
            if any(manager.root.iterdir()):
                raise RuntimeError("Workspace cleanup failed")
            if fingerprint(source) != baseline:
                raise RuntimeError("Source package hash changed")
    print(f"PASS 3/3 | source unchanged | cleanup verified | {perf_counter() - started:.3f}s")


if __name__ == "__main__":
    main()
