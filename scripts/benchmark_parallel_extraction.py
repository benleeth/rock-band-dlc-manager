"""Compare real PKG extraction using isolated processes for each measurement."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from benchmark_extraction import (
    EXPECTED_PACKAGES,
    EXPECTED_REJECTION,
    GIB,
    MIB,
    discover_packages,
    peak_memory_mib,
    validate_inventory,
    verify_payloads,
)

from rbmanager.crypto import get_backend
from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.services.package_extractor import ExtractionError, PackageExtractor
from rbmanager.services.package_payload_reader import PackagePayloadReader
from rbmanager.services.source_identity import SourceIdentityService
from rbmanager.services.worker_allocator import WorkerAllocator
from rbmanager.services.workspace_manager import WorkspaceManager

MODES = ("serial", "low", "auto", "max")
HISTORICAL_THROUGHPUT = 49.24
HISTORICAL_PACKAGE = "RB1DLCPACK01OF10.pkg"
TARGET_THROUGHPUT = 250.0
COUNT_KEYS = ("songs", "items", "files", "directories", "bytes", "warnings")


def worker_limit(mode, *, is_native, cpus, chunk_size, memory_budget):
    return (
        WorkerAllocator()
        .allocate(
            mode=ExecutionMode.AUTO if mode == "serial" else ExecutionMode(mode),
            is_native=is_native,
            task_count=10**9,
            available_cpus=1 if mode == "serial" else cpus,
            chunk_size=chunk_size,
            memory_budget=memory_budget,
        )
        .workers
    )


def run_one(source, workspace, mode, chunk_size, memory_budget):
    """Executed in a fresh child so peak RSS does not accumulate between runs."""
    manager = WorkspaceManager(workspace)
    manager.root.mkdir(parents=True, exist_ok=True)
    extractor = PackageExtractor(manager)
    backend = get_backend()
    identity = extractor.identity_service.capture_path(source)
    existing = set(manager.root.iterdir())
    if shutil.disk_usage(manager.root).free < identity.size + 256 * MIB:
        raise RuntimeError("Insufficient free disk space for extraction.")

    # A benchmark-only one-CPU allocation keeps the production native backend
    # and extraction code unchanged for the single-worker control.
    cpu_override = (
        patch.object(WorkerAllocator, "available_cpus", return_value=1)
        if mode == "serial"
        else nullcontext()
    )
    execution_mode = ExecutionMode.AUTO if mode == "serial" else ExecutionMode(mode)

    initial_rss = peak_memory_mib()
    with cpu_override:
        started = perf_counter()
        try:
            result = extractor.extract(
                source,
                mode=execution_mode,
                chunk_size=chunk_size,
                memory_budget=memory_budget,
            )
        except ExtractionError as exc:
            if source.name != EXPECTED_REJECTION or "unexpected_location" not in str(exc):
                raise
            extractor.identity_service.verify_path(source, identity)
            if set(manager.root.iterdir()) != existing:
                raise RuntimeError("Rejected package left workspace artifacts.") from exc
            return {"status": "rejected", "reason": "unexpected_location", "backend": backend.name}
        extraction_time = perf_counter() - started
        extraction_rss = peak_memory_mib()

    try:
        if source.name == EXPECTED_REJECTION:
            raise RuntimeError("Unsupported license package was accepted.")

        started = perf_counter()
        verified, verified_bytes = verify_payloads(extractor, result)
        verification_time = perf_counter() - started
        extractor.identity_service.verify_path(source, identity)

        metrics = {
            "status": "accepted",
            "backend": backend.name,
            "songs": result.song_count,
            "items": result.inspection.item_count,
            "files": verified,
            "directories": result.directories_created,
            "bytes": verified_bytes,
            "warnings": result.inspection.validation.warning_count,
            "extraction_time": extraction_time,
            "verification_time": verification_time,
            "initial_rss": initial_rss,
            "extraction_rss": extraction_rss,
            "final_rss": peak_memory_mib(),
            "throughput": verified_bytes / MIB / extraction_time,
        }
    finally:
        started = perf_counter()
        manager.cleanup(result.workspace)
        cleanup_time = perf_counter() - started
        if result.workspace.root.exists() or set(manager.root.iterdir()) != existing:
            raise RuntimeError("Workspace cleanup failed.")

    metrics["cleanup_time"] = cleanup_time
    return metrics


def run_child(source, workspace, mode, chunk_kib, memory_mib):
    # Parent owns an isolated directory and removes it even if the child
    # fails before reporting a completed extraction. Never reuse another
    # operation's directory.
    with tempfile.TemporaryDirectory(prefix="measurement-", dir=workspace) as directory:
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            str(source),
            "--workspace",
            directory,
            "--chunk-kib",
            str(chunk_kib),
            "--memory-mib",
            str(memory_mib),
            "--child",
            mode,
        ]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        if completed.returncode:
            details = completed.stderr.strip() or completed.stdout.strip()
            raise RuntimeError(f"Child failed (exit {completed.returncode}): {details}")
        return json.loads(completed.stdout)


def mib(value):
    return "n/a" if value is None else f"{value:.2f}"


def signature(metrics):
    if metrics["status"] == "rejected":
        return ("rejected", metrics["reason"])
    return ("accepted", *(metrics[key] for key in COUNT_KEYS))


def print_summary(records, modes):
    print("\n" + "=" * 90)
    print("MODE COMPARISON — aggregate accepted-package throughput")
    print("=" * 90)
    print(
        f"{'Mode':<8} {'Runs':>5} {'Extract (s)':>13} {'Verify (s)':>12} "
        f"{'MiB/s':>10} {'Peak RSS':>10} {'vs serial':>10}"
    )
    rates = {}
    summaries = {}
    for mode in modes:
        accepted = [
            metrics
            for _, _, selected, metrics in records
            if selected == mode and metrics["status"] == "accepted"
        ]
        if not accepted:
            continue
        extraction = sum(row["extraction_time"] for row in accepted)
        verification = sum(row["verification_time"] for row in accepted)
        rate = sum(row["bytes"] for row in accepted) / MIB / extraction
        rss = [row["extraction_rss"] for row in accepted if row["extraction_rss"] is not None]
        rates[mode] = rate
        summaries[mode] = (len(accepted), extraction, verification, max(rss, default=None))

    serial = rates.get("serial")
    for mode in modes:
        if mode not in summaries:
            print(f"{mode:<8} No accepted packages")
            continue
        count, extraction, verification, rss = summaries[mode]
        rate = rates[mode]
        speedup = "n/a" if not serial else f"{rate / serial:.2f}x"
        print(
            f"{mode:<8} {count:>5} {extraction:>13.3f} {verification:>12.3f} "
            f"{rate:>10.2f} {mib(rss):>10} {speedup:>10}"
        )

    print("\nPer-package median extraction throughput (MiB/s)")
    for source in dict.fromkeys(source for source, _, _, _ in records):
        print(f"  {source.name}")
        for mode in modes:
            values = [
                metrics["throughput"]
                for path, _, selected, metrics in records
                if path == source and selected == mode and metrics["status"] == "accepted"
            ]
            if not values:
                continue
            rate = median(values)
            history = (
                f" | {rate / HISTORICAL_THROUGHPUT:.2f}x original Python extraction"
                if source.name == HISTORICAL_PACKAGE
                else ""
            )
            print(f"    {mode:<6} {rate:>9.2f}{history}")

    print(f"\nExtraction target: {TARGET_THROUGHPUT:.0f} MiB/s")
    if "auto" in rates:
        print(
            f"Auto aggregate: {rates['auto']:.2f} MiB/s "
            f"({rates['auto'] / TARGET_THROUGHPUT:.2f}x target)"
        )
    print("RSS is measured per fresh process, through successful extraction (includes imports).")
    print("Verification is untimed for extraction throughput; its time is reported separately.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="PKG file or recursively scanned directory.")
    parser.add_argument("--workspace", type=Path, default=Path("workspace/parallel-benchmark"))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--chunk-kib", type=int, default=256)
    parser.add_argument("--memory-mib", type=int, default=32)
    parser.add_argument("--full-inventory", action="store_true")
    parser.add_argument("--allow-python", action="store_true", help="Allow non-native benchmark.")
    parser.add_argument("--child", choices=MODES, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    chunk_size = args.chunk_kib * 1024
    memory_budget = args.memory_mib * MIB
    if not 0 < chunk_size <= PackagePayloadReader.MAX_READ_SIZE:
        parser.error("Invalid --chunk-kib.")
    if memory_budget < 4 * chunk_size:
        parser.error("--memory-mib must accommodate at least one worker (4 × chunk size).")
    if args.repeats < 1 or len(set(args.modes)) != len(args.modes):
        parser.error("Positive repeats and unique modes are required.")

    if args.child:
        print(
            json.dumps(run_one(args.source, args.workspace, args.child, chunk_size, memory_budget))
        )
        return 0

    try:
        packages = [p.resolve() for p in discover_packages(args.source)]
    except ValueError as exc:
        parser.error(str(exc))
    if len(set(packages)) != len(packages):
        parser.error("Source contains duplicate resolved package paths.")
    if args.full_inventory and (not args.source.is_dir() or len(packages) != EXPECTED_PACKAGES):
        parser.error(f"--full-inventory requires a directory containing {EXPECTED_PACKAGES} PKGs.")

    backend = get_backend()
    if not backend.is_native and not args.allow_python:
        parser.error("Native extension unavailable. Build it or explicitly use --allow-python.")
    cpus = WorkerAllocator.available_cpus()
    workspace = args.workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    identities = SourceIdentityService()
    expected = {source: identities.capture_path(source) for source in packages}

    print("ROCK BAND DLC PARALLEL EXTRACTION BENCHMARK")
    print(f"Source: {args.source.resolve()}")
    inventory_gib = sum(identity.size for identity in expected.values()) / GIB
    print(f"Packages: {len(packages)}; size: {inventory_gib:.2f} GiB")
    print(f"Backend: {backend.name}; available CPUs: {cpus}")
    print(f"Chunk size: {args.chunk_kib} KiB; payload budget: {args.memory_mib} MiB")
    print(f"Repeats: {args.repeats}")
    for mode in args.modes:
        limit = worker_limit(
            mode,
            is_native=backend.is_native,
            cpus=cpus,
            chunk_size=chunk_size,
            memory_budget=memory_budget,
        )
        print(f"  {mode:<6} configured debug worker ceiling: {limit}")
    print("Each measurement uses a fresh process. Caches are not flushed.")
    print("Verification: SHA-256 of every extracted file vs sequential source decryption.")
    records = []
    signatures = {}
    started = perf_counter()
    total = args.repeats * len(packages) * len(args.modes)

    try:
        # Rotate modes across repetitions to reduce fixed-order cache bias.
        for repeat in range(args.repeats):
            shift = repeat % len(args.modes)
            order = args.modes[shift:] + args.modes[:shift]
            for source in packages:
                for mode in order:
                    identities.verify_path(source, expected[source])
                    print(
                        f"\n[{len(records) + 1}/{total}] {source.name} | {mode} "
                        f"| repeat {repeat + 1}/{args.repeats}",
                        flush=True,
                    )
                    row = run_child(source, workspace, mode, args.chunk_kib, args.memory_mib)
                    identities.verify_path(source, expected[source])
                    if row["backend"] != backend.name:
                        raise RuntimeError("Backend changed between processes.")
                    current = signature(row)
                    if signatures.setdefault(source, current) != current:
                        raise RuntimeError(f"Extraction inventory differs for {source.name}.")
                    records.append((source, repeat, mode, row))
                    if row["status"] == "rejected":
                        print(f"EXPECTED REJECTION: {row['reason']}")
                        continue
                    print(f"  Songs: {row['songs']:,}; files verified: {row['files']:,}")
                    print(f"  Bytes verified: {row['bytes']:,}")
                    print(
                        f"  Extraction: {row['extraction_time']:.3f}s; "
                        f"verification: {row['verification_time']:.3f}s"
                    )
                    print(f"  Extraction throughput: {row['throughput']:.2f} MiB/s")
                    print(
                        f"  RSS (MiB): initial={mib(row['initial_rss'])}, "
                        f"extraction peak={mib(row['extraction_rss'])}, "
                        f"verification peak={mib(row['final_rss'])}"
                    )
                    print(f"  Cleanup: {row['cleanup_time']:.3f}s")
                    print("  PASS — all payload hashes match", flush=True)

        if args.full_inventory:
            for repeat in range(args.repeats):
                for mode in args.modes:
                    totals = dict.fromkeys(("accepted", "rejected", *COUNT_KEYS), 0)
                    for _, iteration, selected, row in records:
                        if iteration == repeat and selected == mode:
                            totals[row["status"]] += 1
                            if row["status"] == "accepted":
                                for key in COUNT_KEYS:
                                    totals[key] += row[key]
                    mismatches = validate_inventory(totals)
                    if mismatches:
                        raise RuntimeError(f"{mode} inventory mismatch: {', '.join(mismatches)}")
    except (Exception, KeyboardInterrupt) as exc:
        print(f"\nBENCHMARK FAILED: {exc}", file=sys.stderr)
        return 1

    print_summary(records, args.modes)
    print(f"\nTotal elapsed: {perf_counter() - started:.3f}s")
    print(f"Measurements completed: {len(records)}/{total}")
    print("All source identities and accepted payload hashes verified.")
    print("PARALLEL EXTRACTION BENCHMARK COMPLETE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
