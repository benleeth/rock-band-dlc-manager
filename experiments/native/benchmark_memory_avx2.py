
import argparse
import json
import resource
import statistics
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter

from benchmark_xor_avx2 import (
    CHUNK_SIZES,
    DEFAULT_CHUNK_SIZE,
    EXPECTED_HASH,
    PAYLOAD_SIZE,
    Implementation,
    load_implementations,
    process_payload,
)
from Cryptodome.Util.strxor import strxor

from rbmanager.vendor.pykg.engine import debug_keystream

MIB = 1024 * 1024
REPEATS = 5

IMPLEMENTATIONS = (
    "Python",
    "Rolling",
    "Separate",
    "Fused",
)


@dataclass(frozen=True, slots=True)
class MemoryResult:
    implementation: str
    chunk_size: int
    throughput: float
    initial_peak_bytes: int
    processing_peak_bytes: int
    final_peak_bytes: int
    payload_hash: str

    @property
    def additional_peak_bytes(self) -> int:
        return (
            self.processing_peak_bytes
            - self.initial_peak_bytes
        )


def peak_rss_bytes() -> int:
    usage = resource.getrusage(
        resource.RUSAGE_SELF
    )

    peak = int(usage.ru_maxrss)

    if sys.platform == "darwin":
        return peak

    if sys.platform.startswith("linux"):
        return peak * 1024

    raise RuntimeError(
        f"Unsupported RSS platform: {sys.platform}"
    )


def python_crypt(
    key: bytes,
    first_block: int,
    data: bytes,
) -> bytes:
    return strxor(
        data,
        debug_keystream(
            key,
            first_block,
            len(data),
        ),
    )


def get_implementation(
    name: str,
) -> Implementation:
    if name == "Python":
        return Implementation(
            "Python",
            python_crypt,
        )

    for implementation in load_implementations():
        if implementation.name == name:
            return implementation

    raise ValueError(
        f"Unknown implementation: {name}"
    )


def run_worker(
    name: str,
    chunk_size: int,
) -> MemoryResult:
    implementation = get_implementation(name)

    initial_peak = peak_rss_bytes()

    # Warmup is included in the processing peak.
    process_payload(
        implementation,
        chunk_size,
    )

    samples: list[float] = []

    for _ in range(REPEATS):
        start = perf_counter()

        process_payload(
            implementation,
            chunk_size,
        )

        elapsed = perf_counter() - start

        samples.append(
            (PAYLOAD_SIZE / MIB) / elapsed
        )

    processing_peak = peak_rss_bytes()

    # Hash verification is deliberately performed
    # after measuring the processing peak.
    payload_hash = process_payload(
        implementation,
        chunk_size,
        verify=True,
    )

    final_peak = peak_rss_bytes()

    if payload_hash != EXPECTED_HASH:
        raise AssertionError(
            f"{name}: payload hash mismatch "
            f"at chunk size {chunk_size}"
        )

    return MemoryResult(
        implementation=name,
        chunk_size=chunk_size,
        throughput=statistics.median(samples),
        initial_peak_bytes=initial_peak,
        processing_peak_bytes=processing_peak,
        final_peak_bytes=final_peak,
        payload_hash=payload_hash,
    )


def run_subprocess(
    name: str,
    chunk_size: int,
) -> MemoryResult:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        "--implementation",
        name,
        "--chunk-size",
        str(chunk_size),
    ]

    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True,
    )

    data = json.loads(completed.stdout)

    return MemoryResult(**data)


def print_header() -> None:
    print(
        f"{'Implementation':<16}"
        f"{'MiB/s':>10}"
        f"{'Initial':>10}"
        f"{'Peak':>10}"
        f"{'Added':>10}"
        f"{'Final':>10}"
    )

    print("-" * 66)


def print_result(
    result: MemoryResult,
) -> None:
    print(
        f"{result.implementation:<16}"
        f"{result.throughput:>10.2f}"
        f"{result.initial_peak_bytes / MIB:>10.2f}"
        f"{result.processing_peak_bytes / MIB:>10.2f}"
        f"{result.additional_peak_bytes / MIB:>10.2f}"
        f"{result.final_peak_bytes / MIB:>10.2f}",
        flush=True,
    )


def print_summary(
    results: list[MemoryResult],
) -> None:
    defaults = {
        result.implementation: result
        for result in results
        if result.chunk_size == DEFAULT_CHUNK_SIZE
    }

    python = defaults["Python"]
    rolling = defaults["Rolling"]
    separate = defaults["Separate"]
    fused = defaults["Fused"]

    print("\nDEFAULT CHUNK RESULTS")
    print_header()

    for name in IMPLEMENTATIONS:
        print_result(defaults[name])

    print("\nMEMORY COMPARISON")

    for baseline in (python, rolling, separate):
        peak_difference = (
            baseline.processing_peak_bytes
            - fused.processing_peak_bytes
        )

        peak_reduction = (
            peak_difference
            / baseline.processing_peak_bytes
            * 100
        )

        additional_difference = (
            baseline.additional_peak_bytes
            - fused.additional_peak_bytes
        )

        print(
            f"Fused vs {baseline.implementation}:"
        )

        print(
            f"  Processing peak reduction: "
            f"{peak_difference / MIB:+.2f} MiB "
            f"({peak_reduction:+.2f}%)"
        )

        print(
            f"  Additional peak reduction: "
            f"{additional_difference / MIB:+.2f} MiB"
        )

        if baseline.additional_peak_bytes > 0:
            additional_reduction = (
                additional_difference
                / baseline.additional_peak_bytes
                * 100
            )

            print(
                f"  Additional peak reduction: "
                f"{additional_reduction:+.2f}%"
            )
        else:
            print(
                "  Additional peak reduction: "
                "not measurable as a percentage"
            )

    fastest_fused = max(
        (
            result
            for result in results
            if result.implementation == "Fused"
        ),
        key=lambda result: result.throughput,
    )

    largest_fused_peak = max(
        result.processing_peak_bytes
        for result in results
        if result.implementation == "Fused"
    )

    print("\nOVERALL RESULTS")

    print(
        f"Default fused throughput: "
        f"{fused.throughput:.2f} MiB/s"
    )

    print(
        f"Default fused processing peak: "
        f"{fused.processing_peak_bytes / MIB:.2f} MiB"
    )

    print(
        f"Default fused additional peak: "
        f"{fused.additional_peak_bytes / MIB:.2f} MiB"
    )

    print(
        f"Fastest fused chunk: "
        f"{fastest_fused.chunk_size // 1024} KiB"
    )

    print(
        f"Peak fused throughput: "
        f"{fastest_fused.throughput:.2f} MiB/s"
    )

    print(
        f"Largest fused processing peak: "
        f"{largest_fused_peak / MIB:.2f} MiB"
    )

    print(
        f"Default speedup over Python: "
        f"{fused.throughput / python.throughput:.2f}x"
    )


def write_results(
    destination: Path,
    results: list[MemoryResult],
) -> None:
    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    records = []

    for result in results:
        record = asdict(result)

        record["additional_peak_bytes"] = (
            result.additional_peak_bytes
        )

        records.append(record)

    document = {
        "platform": sys.platform,
        "python_version": sys.version,
        "payload_size": PAYLOAD_SIZE,
        "repeats": REPEATS,
        "default_chunk_size": DEFAULT_CHUNK_SIZE,
        "expected_hash": EXPECTED_HASH,
        "results": records,
    }

    destination.write_text(
        json.dumps(document, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="AVX2 crypto memory benchmark"
    )

    parser.add_argument(
        "--worker",
        action="store_true",
    )

    parser.add_argument(
        "--implementation",
        choices=IMPLEMENTATIONS,
    )

    parser.add_argument(
        "--chunk-size",
        type=int,
        choices=CHUNK_SIZES,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "workspace/crypto-native-avx2-memory.json"
        ),
    )

    args = parser.parse_args()

    if args.worker:
        if (
            args.implementation is None
            or args.chunk_size is None
        ):
            parser.error(
                "--worker requires --implementation "
                "and --chunk-size"
            )

        result = run_worker(
            args.implementation,
            args.chunk_size,
        )

        print(json.dumps(asdict(result)))
        return

    start = perf_counter()

    print("ROCK BAND DLC AVX2 MEMORY BENCHMARK")
    print(f"Platform: {sys.platform}")
    print(f"Implementations: {len(IMPLEMENTATIONS)}")
    print(f"Payload: {PAYLOAD_SIZE // MIB} MiB")
    print(f"Chunk configurations: {len(CHUNK_SIZES)}")
    print(f"Repeats: {REPEATS}")
    print("Process isolation: enabled")
    print("Memory units: MiB")
    print("Throughput units: MiB/s")

    results: list[MemoryResult] = []

    for chunk_size in CHUNK_SIZES:
        print(
            f"\nCHUNK SIZE: {chunk_size // 1024} KiB",
            flush=True,
        )

        print_header()

        for name in IMPLEMENTATIONS:
            result = run_subprocess(
                name,
                chunk_size,
            )

            results.append(result)

            print_result(result)

    print_summary(results)

    print("\nPAYLOAD VERIFICATION")
    print(f"Configurations verified: {len(results)}")
    print(f"SHA-256: {EXPECTED_HASH}")
    print("All payload hashes match.")

    write_results(
        args.output,
        results,
    )

    elapsed = perf_counter() - start

    print(f"\nResults written to: {args.output}")
    print(f"Benchmark time: {elapsed:.2f}s")
    print("AVX2 MEMORY BENCHMARK COMPLETE")


if __name__ == "__main__":
    main()
