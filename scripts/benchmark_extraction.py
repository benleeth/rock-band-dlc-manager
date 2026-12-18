import argparse
import hashlib
import shutil
import sys
from pathlib import Path
from time import perf_counter

from rbmanager.services.package_extractor import (
    ExtractionError,
    PackageExtractor,
)
from rbmanager.services.workspace_manager import WorkspaceManager

try:
    import resource
except ImportError:
    resource = None


EXPECTED_REJECTION = "UP0006-BLUS30050_00-RB1EXPORTCCF0099.pkg"

EXPECTED_PACKAGES = 23
EXPECTED_ACCEPTED = 22
EXPECTED_REJECTED = 1
EXPECTED_SONGS = 2101
EXPECTED_ITEMS = 19940
EXPECTED_FILES = 15672

MIB = 1024**2
GIB = 1024**3


def peak_memory_mib():
    if resource is None:
        return None

    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    if sys.platform == "darwin":
        return usage / MIB

    if sys.platform.startswith("linux"):
        return usage / 1024

    return None


def print_memory(initial_memory=None):
    memory = peak_memory_mib()

    if memory is None:
        print("Peak process memory: unavailable")
        return

    print(f"Peak process memory: {memory:.2f} MiB")

    if initial_memory is not None:
        increase = memory - initial_memory
        print(f"Additional peak RSS: {increase:.2f} MiB")


def discover_packages(source):
    if source.is_file():
        if source.suffix.lower() != ".pkg":
            raise ValueError("Source file must be a .pkg file.")

        return [source.resolve()]

    if source.is_dir():
        packages = sorted(
            path for path in source.rglob("*") if path.is_file() and path.suffix.lower() == ".pkg"
        )

        if not packages:
            raise ValueError("No PKG files found in source directory.")

        return packages

    raise ValueError("Source must be an existing PKG file or directory.")


def verify_payloads(extractor, result):
    header = result.inspection.header

    if header is None:
        raise RuntimeError("Validated package header is unavailable.")

    verified = 0
    verified_bytes = 0

    with result.source.open("rb") as stream:
        extractor.identity_service.verify(
            stream,
            result.source_identity,
        )

        for item in result.inspection.items:
            if not item.is_file:
                continue

            source_hash = hashlib.sha256()

            for chunk in extractor.payload_reader.iter_chunks(
                stream,
                header,
                item,
            ):
                source_hash.update(chunk)

            target = result.destination / item.name

            with target.open("rb") as extracted:
                extracted_hash = hashlib.file_digest(
                    extracted,
                    "sha256",
                )

            if source_hash.digest() != extracted_hash.digest():
                raise RuntimeError(f"Payload hash mismatch: {item.name}")

            verified += 1
            verified_bytes += item.data_size

        extractor.identity_service.verify(
            stream,
            result.source_identity,
        )

    if verified != result.files_written:
        raise RuntimeError("Verified file count mismatch.")

    if verified_bytes != result.bytes_written:
        raise RuntimeError("Verified byte count mismatch.")

    return verified, verified_bytes


def benchmark_package(source, extractor, manager):
    identity = extractor.identity_service.capture_path(source)
    existing_workspaces = set(manager.root.iterdir())

    required_space = identity.size + 256 * MIB
    free_space = shutil.disk_usage(manager.root).free

    if free_space < required_space:
        raise RuntimeError("Insufficient disk space.")

    started = perf_counter()

    try:
        result = extractor.extract(source)
    except ExtractionError as exc:
        if source.name != EXPECTED_REJECTION:
            raise

        if "unexpected_location" not in str(exc):
            raise RuntimeError(f"Package rejected for unexpected reason: {exc}") from exc

        extractor.identity_service.verify_path(
            source,
            identity,
        )

        if set(manager.root.iterdir()) != existing_workspaces:
            raise RuntimeError("Rejected package left workspace artifacts.") from exc

        print(f"Expected rejection: {exc}")

        return None

    extraction_time = perf_counter() - started

    try:
        if source.name == EXPECTED_REJECTION:
            raise RuntimeError("Unsupported license package was accepted.")

        started = perf_counter()

        verified, verified_bytes = verify_payloads(
            extractor,
            result,
        )

        verification_time = perf_counter() - started

        extractor.identity_service.verify_path(
            source,
            identity,
        )

        throughput = result.bytes_written / MIB / extraction_time

        metrics = {
            "songs": result.song_count,
            "items": result.inspection.item_count,
            "files": verified,
            "directories": result.directories_created,
            "bytes": verified_bytes,
            "warnings": result.inspection.validation.warning_count,
            "extraction_time": extraction_time,
            "verification_time": verification_time,
        }

        print(f"Songs: {metrics['songs']:,}")
        print(f"Items: {metrics['items']:,}")
        print(f"Files verified: {verified:,}")
        print(f"Directories: {metrics['directories']:,}")
        print(f"Bytes verified: {verified_bytes:,}")
        print(f"Warnings: {metrics['warnings']}")
        print(f"Extraction: {extraction_time:.3f}s")
        print(f"Verification: {verification_time:.3f}s")
        print(f"Throughput: {throughput:.2f} MiB/s")

        for warning in result.inspection.validation.warnings:
            print(f"  WARNING: {warning.code}: {warning.message}")

    finally:
        manager.cleanup(result.workspace)

        if result.workspace.root.exists():
            raise RuntimeError("Workspace cleanup failed.")

        if set(manager.root.iterdir()) != existing_workspaces:
            raise RuntimeError("Unexpected workspace changes.")

    print_memory()
    print("PASS")

    return metrics


def validate_inventory(totals):
    expected = {
        "accepted": EXPECTED_ACCEPTED,
        "rejected": EXPECTED_REJECTED,
        "songs": EXPECTED_SONGS,
        "items": EXPECTED_ITEMS,
        "files": EXPECTED_FILES,
    }

    mismatches = []

    for key, expected_value in expected.items():
        actual = totals[key]

        if actual != expected_value:
            mismatches.append(f"{key}: expected {expected_value}, got {actual}")

    return mismatches


def main():
    parser = argparse.ArgumentParser(
        description="Benchmark validated Rock Band PKG extraction.",
    )

    parser.add_argument(
        "source",
        type=Path,
        help="Individual PKG file or directory containing packages.",
    )

    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("workspace/benchmark"),
        help="Temporary benchmark workspace root.",
    )

    parser.add_argument(
        "--full-inventory",
        action="store_true",
        help="Enforce the original 23-package regression baseline.",
    )

    args = parser.parse_args()

    if args.full_inventory and not args.source.is_dir():
        parser.error("--full-inventory requires a source directory.")

    try:
        packages = discover_packages(args.source)
    except ValueError as exc:
        parser.error(str(exc))

    if args.full_inventory and len(packages) != EXPECTED_PACKAGES:
        parser.error(f"Expected {EXPECTED_PACKAGES} packages, found {len(packages)}.")

    manager = WorkspaceManager(args.workspace)
    manager.root.mkdir(parents=True, exist_ok=True)

    extractor = PackageExtractor(manager)

    totals = {
        "accepted": 0,
        "rejected": 0,
        "songs": 0,
        "items": 0,
        "files": 0,
        "directories": 0,
        "bytes": 0,
        "warnings": 0,
        "extraction_time": 0.0,
        "verification_time": 0.0,
    }

    failures = []
    throughputs = []

    initial_memory = peak_memory_mib()

    if args.full_inventory:
        mode = "Full inventory regression"
    elif args.source.is_file():
        mode = "Single package"
    else:
        mode = "Directory benchmark"

    print("ROCK BAND DLC EXTRACTION BENCHMARK")
    print(f"Mode: {mode}")
    print(f"Source: {args.source.resolve()}")
    print(f"Packages: {len(packages)}")

    inventory_size = sum(path.stat().st_size for path in packages)

    print(f"Inventory size: {inventory_size / GIB:.2f} GiB")

    if initial_memory is not None:
        print(f"Initial peak RSS: {initial_memory:.2f} MiB")

    started = perf_counter()

    for index, source in enumerate(packages, start=1):
        print("\n" + "=" * 72)
        print(f"[{index}/{len(packages)}] {source.name}")
        print(f"Package size: {source.stat().st_size:,} bytes")
        print("=" * 72, flush=True)

        try:
            metrics = benchmark_package(
                source,
                extractor,
                manager,
            )
        except Exception as exc:
            failures.append((source, str(exc)))
            print(f"FAIL: {exc}", flush=True)
            continue

        if metrics is None:
            totals["rejected"] += 1
            continue

        totals["accepted"] += 1

        for key, value in metrics.items():
            totals[key] += value

        throughput = metrics["bytes"] / MIB / metrics["extraction_time"]

        throughputs.append((source.name, throughput))

    elapsed = perf_counter() - started

    print("\n" + "=" * 72)
    print("FINAL BENCHMARK SUMMARY")
    print("=" * 72)

    print(f"Mode: {mode}")
    print(f"Packages examined: {len(packages)}")
    print(f"Accepted: {totals['accepted']}")
    print(f"Expected rejections: {totals['rejected']}")
    print(f"Unexpected failures: {len(failures)}")
    print(f"Songs: {totals['songs']:,}")
    print(f"Items: {totals['items']:,}")
    print(f"Files verified: {totals['files']:,}")
    print(f"Directories: {totals['directories']:,}")
    print(f"Bytes verified: {totals['bytes']:,}")
    print(f"GiB verified: {totals['bytes'] / GIB:.2f}")
    print(f"Accepted-package warnings: {totals['warnings']}")
    print(f"Extraction time: {totals['extraction_time']:.3f}s")
    print(f"Verification time: {totals['verification_time']:.3f}s")
    print(f"Total elapsed time: {elapsed:.3f}s")
    print(f"Total elapsed minutes: {elapsed / 60:.2f}")

    if totals["extraction_time"] > 0:
        throughput = totals["bytes"] / MIB / totals["extraction_time"]

        print(f"Aggregate throughput: {throughput:.2f} MiB/s")

    if len(throughputs) > 1:
        fastest = max(
            throughputs,
            key=lambda entry: entry[1],
        )

        slowest = min(
            throughputs,
            key=lambda entry: entry[1],
        )

        print(f"Fastest package: {fastest[0]} ({fastest[1]:.2f} MiB/s)")

        print(f"Slowest package: {slowest[0]} ({slowest[1]:.2f} MiB/s)")

    print_memory(initial_memory)

    if failures:
        print("\nFAILED PACKAGES")

        for source, message in failures:
            print(f"  {source.name}: {message}")

    mismatches = []

    if args.full_inventory:
        mismatches = validate_inventory(totals)

        if mismatches:
            print("\nINVENTORY MISMATCHES")

            for mismatch in mismatches:
                print(f"  {mismatch}")

    if failures or mismatches:
        if args.full_inventory:
            print("\nFULL COMPATIBILITY BENCHMARK FAILED")
        else:
            print("\nEXTRACTION BENCHMARK FAILED")

        return 1

    if args.full_inventory:
        print("\nFULL COMPATIBILITY BENCHMARK SUCCESSFUL")
    elif totals["accepted"] == 0:
        print("\nEXPECTED REJECTION CHECK SUCCESSFUL")
        print("No packages extracted.")
    else:
        print("\nEXTRACTION BENCHMARK SUCCESSFUL")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
