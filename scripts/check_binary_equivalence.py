"""Compare a keep-all rebuild. Exit 0 for identical bytes, 1 for differences."""

import argparse
import hashlib
import tempfile
from itertools import zip_longest
from pathlib import Path

from benchmark_curation import fingerprint, snapshot

from rbmanager.services.workspace_manager import WorkspaceManager


def regions(header, end):
    meta = header["meta_offset"]
    data = header["data_offset"]
    footer = data + header["data_size"]
    return (
        ("Header", 128),
        ("Header digest area", meta),
        ("Metadata", data - 64),
        ("Metadata digest area", data),
        ("Item table", data + 32 * header["item_count"]),
        ("Names and payloads", footer),
        ("Footer prefix", footer + 64),
        ("Package digest", footer + 84),
        ("Footer tail", footer + 96),
        ("Beyond original layout", end),
    )


def compare_files(source, output, header):
    sizes = (source.stat().st_size, output.stat().st_size)
    print(f"Original: {sizes[0]:,} bytes | Rebuilt: {sizes[1]:,} bytes")
    left, right = hashlib.sha256(), hashlib.sha256()
    total = start = 0
    with source.open("rb") as a, output.open("rb") as b:
        for label, stop in regions(header, max(sizes)):
            if stop <= start:
                continue
            count, first, last = 0, None, None
            while start < stop:
                size = min(1024 * 1024, stop - start)
                x, y = a.read(size), b.read(size)
                left.update(x)
                right.update(y)
                if x != y:
                    for i, (u, v) in enumerate(zip_longest(x, y)):
                        if u != v:
                            if first is None:
                                first = start + i
                            last = start + i
                            count += 1
                start += size
            total += count
            detail = "" if not count else f" | first={first:#x} last={last:#x}"
            print(f"{label:24} {count:>12,} differing bytes{detail}")
        if a.read(1) or b.read(1) or (a.tell(), b.tell()) != sizes:
            raise RuntimeError("File length changed during comparison")
    print(f"Original SHA-256: {left.hexdigest()}")
    print(f"Rebuilt  SHA-256: {right.hexdigest()}")
    print(f"Total differing bytes: {total:,}")
    return total, left.digest()


def run(manager, source, baseline):
    from rbmanager.services.curation_verifier import CurationVerifier
    from rbmanager.services.package_builder import PackageBuilder
    from rbmanager.services.package_extractor import PackageExtractor
    from rbmanager.services.prepackaging import PrepackagingValidator

    extractor = PackageExtractor(manager)
    original = extractor.extract(source)
    try:
        songs = original.inspection.songs
        print(f"{source.name} | retaining all {len(songs)} songs")
        expected = snapshot(original.destination)
        curator = CurationVerifier(manager)
        plan = curator.plan(original, [song.identifier for song in songs])
        curator.curate(original, plan)
        prepared = PrepackagingValidator(manager).prepare(original, plan)
        output = PackageBuilder(manager).build(prepared)
        rebuilt = extractor.extract(output)
        try:
            if snapshot(rebuilt.destination) != expected or rebuilt.inspection.songs != songs:
                raise RuntimeError("Extracted content or song metadata changed")
            print("PASS extracted tree, file hashes and song metadata")
            print("Absolute offsets grouped by original package layout")
            total, digest = compare_files(source, output, original.inspection.header)
            if digest != baseline:
                raise RuntimeError("Source changed before comparison")
            return total
        finally:
            manager.cleanup(rebuilt.workspace)
    finally:
        manager.cleanup(original.workspace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    baseline = fingerprint(source)
    with tempfile.TemporaryDirectory() as temp:
        manager = WorkspaceManager(Path(temp))
        total = run(manager, source, baseline)
        if any(manager.root.iterdir()):
            raise RuntimeError("Workspace cleanup failed")
    if fingerprint(source) != baseline:
        raise RuntimeError("Source package changed")
    print("PASS source unchanged and cleanup verified")
    print("BINARY DIFFERENCES FOUND" if total else "BYTE-FOR-BYTE IDENTICAL")
    return int(bool(total))


if __name__ == "__main__":
    raise SystemExit(main())
