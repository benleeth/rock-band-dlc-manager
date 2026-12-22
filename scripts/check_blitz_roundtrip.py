"""Rebuild and re-extract all three selections from a two-song debug package."""

import argparse
import hashlib
import tempfile
from pathlib import Path
from time import perf_counter

from benchmark_curation import fingerprint, memory, snapshot

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.workspace_manager import WorkspaceManager


def compare(expected, actual):
    for name in sorted(expected.keys() | actual.keys()):
        if name not in expected or name not in actual or expected[name] != actual[name]:
            raise RuntimeError(f"Tree or payload mismatch at {name}")


def exercise(manager, source, indices):
    extractor = PackageExtractor(manager)
    original = extractor.extract(source)
    try:
        songs = original.inspection.songs
        if len(songs) != 2:
            raise ValueError("Expected exactly two songs")
        chosen = tuple(songs[i] for i in indices)
        titles = ", ".join(song.title for song in chosen)
        print(f"\nTesting {titles}", flush=True)
        before = snapshot(original.destination)
        curator = CurationVerifier(manager)
        plan = curator.plan(original, [song.identifier for song in chosen])
        expected = dict(before)
        if len(chosen) == 1:
            removed = songs[1 - indices[0]]
            folder = plan.dta_path.parent / removed.asset_path.split("/")[1]
            relative = folder.relative_to(original.destination)
            expected = {p: v for p, v in before.items() if not p.is_relative_to(relative)}
            raw = plan.dta_path.read_bytes()
            block = removed.raw_dta.encode(original.inspection.dta_encoding)
            if raw.count(block) != 1:
                raise RuntimeError("Excluded song block is ambiguous")
            dta = plan.dta_path.relative_to(original.destination)
            expected[dta] = hashlib.sha256(raw.replace(block, b"", 1)).digest()

        curator.curate(original, plan)
        prepared = PrepackagingValidator(manager).prepare(original, plan)
        builder = PackageBuilder(manager)
        started = perf_counter()
        package = builder.build(prepared)
        elapsed = perf_counter() - started
        size = package.stat().st_size
        print(f"Build including validation: {elapsed:.3f}s")
        print(f"Output: {size:,} bytes | savings: {1 - size / source.stat().st_size:.2%}")
        rebuilt = extractor.extract(package)
        try:
            if rebuilt.inspection.songs != chosen:
                raise RuntimeError("Song metadata or order changed")
            if rebuilt.inspection.header["content_id"] != original.inspection.header["content_id"]:
                raise RuntimeError("Content ID changed")
            compare(expected, snapshot(rebuilt.destination))
            compare(before, snapshot(original.destination))
            for warning in rebuilt.inspection.validation.warnings:
                print(f"WARNING {warning.code}: {warning.path}")
            print(f"PASS {rebuilt.files_written} files | peak process RSS: {memory()}")
        finally:
            manager.cleanup(rebuilt.workspace)
    finally:
        manager.cleanup(original.workspace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    started = perf_counter()
    digest = fingerprint(source)
    print(f"{source.name} | {source.stat().st_size:,} bytes | SHA-256 {digest.hex()}")
    with tempfile.TemporaryDirectory(prefix="blitz-roundtrip-") as directory:
        manager = WorkspaceManager(Path(directory))
        for selection in ((0,), (1,), (0, 1)):
            try:
                exercise(manager, source, selection)
            finally:
                if fingerprint(source) != digest:
                    raise RuntimeError("Source package changed")
            if any(manager.root.iterdir()):
                raise RuntimeError("Workspace cleanup failed")
    print(f"\nPASS 3/3 | source unchanged | cleanup verified | {perf_counter() - started:.3f}s")


if __name__ == "__main__":
    main()
