"""Compare verified keep-all builds against a single-worker reference."""

import argparse
import shutil
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from benchmark_curation import fingerprint, memory

from rbmanager.crypto import get_backend
from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.worker_allocator import WorkerAllocator
from rbmanager.services.workspace_manager import WorkspaceManager
from rbmanager.vendor.pykg import engine

MODES = ("sequential", "low", "auto", "max")


def compare(reference, candidate):
    offset = 0
    with reference.open("rb") as left, candidate.open("rb") as right:
        while True:
            a = left.read(1024**2)
            b = right.read(1024**2)
            if a != b:
                index = next(
                    (i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y),
                    min(len(a), len(b)),
                )
                raise RuntimeError(f"Output mismatch at byte {offset + index:,}")
            if not a:
                return offset
            offset += len(a)


def run(manager, prepared, label, cpus):
    sequential = label == "sequential"
    mode = ExecutionMode.AUTO if sequential else ExecutionMode(label)
    builder = PackageBuilder(manager, mode=mode)
    original = engine.repack_pkg
    samples = []

    def measured(*args, **kwargs):
        workers = kwargs["writer_executor"].allocation.workers
        start = perf_counter()
        result = original(*args, **kwargs)
        samples.append((workers, perf_counter() - start))
        return result

    # Limit both the writer and verification for the baseline. Keep native code enabled.
    limit = 1 if sequential else cpus
    with (
        patch.object(WorkerAllocator, "available_cpus", staticmethod(lambda: limit)),
        patch.object(engine, "repack_pkg", measured),
    ):
        start = perf_counter()
        output = builder.build(prepared)
        elapsed = perf_counter() - start
    [(workers, writer)] = samples
    if sequential and workers != 1:
        raise RuntimeError("Sequential baseline used multiple workers")
    return output, workers, writer, elapsed


def benchmark(manager, prepared, repeats):
    cpus = WorkerAllocator.available_cpus()
    print(f"Backend: {get_backend().name} | CPUs: {cpus} | repeats per mode: {repeats}")
    print(f"Songs: {len(prepared.plan.retained_songs)} | files: {len(prepared.files)}")
    print("Building untimed single-worker reference...", flush=True)
    output, _, _, _ = run(manager, prepared, "sequential", cpus)
    reference = output.rename(manager.root / "reference.pkg")
    digest = fingerprint(reference)
    size = reference.stat().st_size
    mib = size / 1024**2
    print(f"Reference: {size:,} bytes | SHA-256: {digest.hex()}")
    results = {label: [] for label in MODES}
    for index in range(repeats):
        shift = index % len(MODES)
        for label in MODES[shift:] + MODES[:shift]:
            output, workers, writer, elapsed = run(manager, prepared, label, cpus)
            if compare(reference, output) != size:
                raise RuntimeError("Unexpected output length")
            output.unlink()
            results[label].append((writer, elapsed))
            print(
                f"[{index + 1}/{repeats}] {label:10} workers={workers} writer={writer:.4f}s "
                f"build={elapsed:.4f}s {mib / elapsed:.2f} MiB/s | identical",
                flush=True,
            )
    if fingerprint(reference) != digest:
        raise RuntimeError("Reference changed")
    reference.unlink()
    baseline = median(t for _, t in results["sequential"])
    print("\nMode          Writer    Build    Build range (s)     MiB/s   Speedup")
    for label, samples in results.items():
        writer = median(w for w, _ in samples)
        times = [t for _, t in samples]
        total = median(times)
        print(
            f"{label:12} {writer:7.3f}  {total:7.3f}  {min(times):7.3f} - {max(times):7.3f}"
            f"  {mib / total:8.2f}  {baseline / total:6.2f}x"
        )
    print(f"Median times in seconds | peak process RSS: {memory()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("--repeats", type=int, default=4)
    args = parser.parse_args()
    if args.repeats < 1 or not args.source.is_file():
        parser.error("Provide an existing package and a positive repeat count")
    source = args.source.resolve(strict=True)
    args.workspace.mkdir(parents=True, exist_ok=True)
    required = 4 * source.stat().st_size + 512 * 1024**2
    if shutil.disk_usage(args.workspace).free < required:
        parser.error(f"Allow {required / 1024**3:.2f} GiB free")
    print(f"Source: {source.name}")
    before = fingerprint(source)
    with tempfile.TemporaryDirectory(dir=args.workspace) as temp:
        manager = WorkspaceManager(Path(temp))
        extraction = PackageExtractor(manager).extract(source)
        try:
            curator = CurationVerifier(manager)
            plan = curator.plan(extraction, [s.identifier for s in extraction.inspection.songs])
            curator.curate(extraction, plan)
            prepared = PrepackagingValidator(manager).prepare(extraction, plan)
            benchmark(manager, prepared, args.repeats)
        finally:
            manager.cleanup(extraction.workspace)
        if any(manager.root.iterdir()):
            raise RuntimeError("Unexpected workspace contents")
    if fingerprint(source) != before:
        raise RuntimeError("Source changed")
    print(f"PASS {4 * args.repeats} identical builds, unchanged source and clean workspace")


if __name__ == "__main__":
    main()
