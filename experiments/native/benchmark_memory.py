import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path
from time import perf_counter

try:
    import resource
except ImportError:
    resource = None

from benchmark_xor import (
    CHUNK_SIZES,
    EXPECTED_HASH,
    PAYLOAD_SIZE,
    REPEATS,
    NativeBackend,
    process_payload,
    python_crypt,
)

IMPLEMENTATIONS = (
    "python",
    "arm64",
    "separate",
    "fused",
)

IMPLEMENTATION_LABELS = {
    "python": "Python",
    "arm64": "ARM64",
    "separate": "Separate",
    "fused": "Fused",
}

DEFAULT_CHUNK_SIZE = 256 * 1024
MIB = 1024 * 1024

SCRIPT_PATH = Path(__file__).resolve()


def peak_rss_bytes() -> int:
    if resource is None:
        raise RuntimeError(
            "RSS measurement requires the resource module."
        )

    usage = resource.getrusage(
        resource.RUSAGE_SELF
    )

    if sys.platform == "darwin":
        # macOS reports ru_maxrss in bytes.
        return int(usage.ru_maxrss)

    if sys.platform.startswith("linux"):
        # Linux reports ru_maxrss in KiB.
        return int(usage.ru_maxrss) * 1024

    raise RuntimeError(
        f"Unsupported RSS platform: {sys.platform}"
    )


def select_implementation(name: str):
    if name == "python":
        return python_crypt

    if name == "arm64":
        backend = NativeBackend(
            "libdebug_keystream_arm64_full.dylib"
        )

        return backend.separate_crypt

    if name in ("separate", "fused"):
        backend = NativeBackend(
            "libdebug_crypt_arm64.dylib"
        )

        if name == "separate":
            return backend.separate_crypt

        return backend.fused_crypt

    raise ValueError(
        f"Unknown implementation: {name}"
    )


def run_worker(
    implementation: str,
    chunk_size: int,
) -> dict:
    function = select_implementation(
        implementation
    )

    initial_peak = peak_rss_bytes()

    # Warm up the implementation.
    process_payload(
        function,
        chunk_size,
    )

    warmup_peak = peak_rss_bytes()

    timings = []

    for _ in range(REPEATS):
        start = perf_counter()

        process_payload(
            function,
            chunk_size,
        )

        timings.append(
            perf_counter() - start
        )

    processing_peak = peak_rss_bytes()

    # Validate the complete payload outside
    # the timed throughput measurements.
    actual_hash = process_payload(
        function,
        chunk_size,
        calculate_hash=True,
    )

    if actual_hash != EXPECTED_HASH:
        raise AssertionError(
            "Payload hash mismatch: "
            f"{implementation}, "
            f"chunk={chunk_size}"
        )

    final_peak = peak_rss_bytes()

    median_elapsed = statistics.median(
        timings
    )

    throughput = (
        PAYLOAD_SIZE / MIB
    ) / median_elapsed

    return {
        "implementation": implementation,
        "chunk_size": chunk_size,
        "initial_peak_rss": initial_peak,
        "warmup_peak_rss": warmup_peak,
        "processing_peak_rss": processing_peak,
        "final_peak_rss": final_peak,
        "additional_peak_rss": (
            processing_peak - initial_peak
        ),
        "median_elapsed": median_elapsed,
        "minimum_elapsed": min(timings),
        "maximum_elapsed": max(timings),
        "throughput": throughput,
        "sha256": actual_hash,
    }


def run_subprocess(
    implementation: str,
    chunk_size: int,
) -> dict:
    command = [
        sys.executable,
        str(SCRIPT_PATH),
        "--worker",
        "--implementation",
        implementation,
        "--chunk-size",
        str(chunk_size),
    ]

    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )

    if completed.returncode != 0:
        raise RuntimeError(
            "Benchmark subprocess failed.\n"
            f"Implementation: {implementation}\n"
            f"Chunk size: {chunk_size}\n"
            f"Exit code: {completed.returncode}\n"
            f"STDOUT:\n{completed.stdout}\n"
            f"STDERR:\n{completed.stderr}"
        )

    try:
        result = json.loads(
            completed.stdout
        )
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Invalid benchmark subprocess output:\n"
            f"{completed.stdout}"
        ) from error

    if result["implementation"] != implementation:
        raise AssertionError(
            "Implementation mismatch."
        )

    if result["chunk_size"] != chunk_size:
        raise AssertionError(
            "Chunk size mismatch."
        )

    if result["sha256"] != EXPECTED_HASH:
        raise AssertionError(
            "Subprocess payload hash mismatch."
        )

    return result


def format_mib(value: int) -> str:
    return f"{value / MIB:.2f}"


def format_chunk(size: int) -> str:
    return f"{size // 1024} KiB"


def print_configuration(result: dict) -> None:
    name = IMPLEMENTATION_LABELS[
        result["implementation"]
    ]

    chunk = format_chunk(
        result["chunk_size"]
    )

    initial = format_mib(
        result["initial_peak_rss"]
    )

    peak = format_mib(
        result["processing_peak_rss"]
    )

    additional = format_mib(
        result["additional_peak_rss"]
    )

    final = format_mib(
        result["final_peak_rss"]
    )

    throughput = result["throughput"]

    print(
        f"{name:>10}"
        f"{chunk:>10}"
        f"{initial:>12}"
        f"{peak:>12}"
        f"{additional:>12}"
        f"{final:>12}"
        f"{throughput:>12.2f}",
        flush=True,
    )


def print_comparison(
    results: dict,
) -> None:
    print()
    print("PEAK PROCESSING RSS — MiB")

    print(
        f"{'Chunk':>10}"
        f"{'Python':>12}"
        f"{'ARM64':>12}"
        f"{'Separate':>12}"
        f"{'Fused':>12}"
    )

    print("-" * 58)

    for chunk_size in CHUNK_SIZES:
        values = [
            format_mib(
                results[
                    (name, chunk_size)
                ]["processing_peak_rss"]
            )
            for name in IMPLEMENTATIONS
        ]

        print(
            f"{format_chunk(chunk_size):>10}"
            + "".join(
                f"{value:>12}"
                for value in values
            )
        )

    print()
    print("ADDITIONAL PEAK RSS — MiB")

    print(
        f"{'Chunk':>10}"
        f"{'Python':>12}"
        f"{'ARM64':>12}"
        f"{'Separate':>12}"
        f"{'Fused':>12}"
    )

    print("-" * 58)

    for chunk_size in CHUNK_SIZES:
        values = [
            format_mib(
                results[
                    (name, chunk_size)
                ]["additional_peak_rss"]
            )
            for name in IMPLEMENTATIONS
        ]

        print(
            f"{format_chunk(chunk_size):>10}"
            + "".join(
                f"{value:>12}"
                for value in values
            )
        )

    print()
    print("THROUGHPUT — MiB/s")

    print(
        f"{'Chunk':>10}"
        f"{'Python':>12}"
        f"{'ARM64':>12}"
        f"{'Separate':>12}"
        f"{'Fused':>12}"
    )

    print("-" * 58)

    for chunk_size in CHUNK_SIZES:
        values = [
            results[
                (name, chunk_size)
            ]["throughput"]
            for name in IMPLEMENTATIONS
        ]

        print(
            f"{format_chunk(chunk_size):>10}"
            + "".join(
                f"{value:>12.2f}"
                for value in values
            )
        )


def print_memory_savings(
    results: dict,
) -> None:
    print()
    print("XOR FUSION MEMORY COMPARISON")

    print(
        f"{'Chunk':>10}"
        f"{'Separate':>12}"
        f"{'Fused':>12}"
        f"{'Saved MiB':>12}"
        f"{'Reduction':>12}"
    )

    print("-" * 58)

    for chunk_size in CHUNK_SIZES:
        separate = results[
            ("separate", chunk_size)
        ]["processing_peak_rss"]

        fused = results[
            ("fused", chunk_size)
        ]["processing_peak_rss"]

        saved = separate - fused

        reduction = (
            saved / separate * 100
            if separate
            else 0.0
        )

        print(
            f"{format_chunk(chunk_size):>10}"
            f"{separate / MIB:>12.2f}"
            f"{fused / MIB:>12.2f}"
            f"{saved / MIB:>+12.2f}"
            f"{reduction:>+11.2f}%"
        )


def print_summary(
    results: dict,
) -> None:
    python = results[
        ("python", DEFAULT_CHUNK_SIZE)
    ]

    original = results[
        ("arm64", DEFAULT_CHUNK_SIZE)
    ]

    separate = results[
        ("separate", DEFAULT_CHUNK_SIZE)
    ]

    fused = results[
        ("fused", DEFAULT_CHUNK_SIZE)
    ]

    peak_saved = (
        separate["processing_peak_rss"]
        - fused["processing_peak_rss"]
    )

    additional_saved = (
        separate["additional_peak_rss"]
        - fused["additional_peak_rss"]
    )

    throughput_gain = (
        fused["throughput"]
        / separate["throughput"]
        - 1
    ) * 100

    fastest = max(
        (
            result
            for result in results.values()
            if result["implementation"] == "fused"
        ),
        key=lambda result: result["throughput"],
    )

    lowest_memory = min(
        (
            result
            for result in results.values()
            if result["implementation"] == "fused"
        ),
        key=lambda result: (
            result["processing_peak_rss"]
        ),
    )

    print()
    print("DEFAULT CHUNK SUMMARY — 256 KiB")

    for name, result in (
        ("Python", python),
        ("Original ARM64", original),
        ("Separate XOR", separate),
        ("Fused XOR", fused),
    ):
        print()
        print(name)

        print(
            "  Peak RSS: "
            f"{format_mib(result['processing_peak_rss'])}"
            " MiB"
        )

        print(
            "  Additional peak RSS: "
            f"{format_mib(result['additional_peak_rss'])}"
            " MiB"
        )

        print(
            "  Throughput: "
            f"{result['throughput']:.2f} MiB/s"
        )

    print()
    print(
        "Fused peak RSS savings: "
        f"{peak_saved / MIB:+.2f} MiB"
    )

    print(
        "Fused additional peak RSS savings: "
        f"{additional_saved / MIB:+.2f} MiB"
    )

    print(
        "Fused throughput improvement: "
        f"{throughput_gain:+.2f}%"
    )

    print(
        "Fused speedup over Python: "
        f"{fused['throughput'] / python['throughput']:.2f}x"
    )

    print(
        "Fastest fused chunk: "
        f"{format_chunk(fastest['chunk_size'])}"
    )

    print(
        "Fastest fused throughput: "
        f"{fastest['throughput']:.2f} MiB/s"
    )

    print(
        "Lowest fused peak RSS chunk: "
        f"{format_chunk(lowest_memory['chunk_size'])}"
    )

    print(
        "Lowest fused peak RSS: "
        f"{format_mib(lowest_memory['processing_peak_rss'])}"
        " MiB"
    )


def run_benchmark(
    output_path: Path | None,
) -> None:
    if resource is None:
        raise RuntimeError(
            "This benchmark requires the resource module."
        )

    print("ROCK BAND DLC NATIVE MEMORY BENCHMARK")
    print(f"Platform: {sys.platform}")
    print(f"Python: {sys.version.split()[0]}")
    print(f"Payload: {PAYLOAD_SIZE // MIB} MiB")
    print(f"Repeats: {REPEATS}")
    print("Timing method: median")
    print("Memory method: isolated process peak RSS")

    configuration_count = (
        len(IMPLEMENTATIONS) * len(CHUNK_SIZES)
    )

    print(
        f"Configurations: {configuration_count}"
    )

    print()
    print("INDIVIDUAL CONFIGURATIONS")

    print(
        f"{'Backend':>10}"
        f"{'Chunk':>10}"
        f"{'Initial':>12}"
        f"{'Peak':>12}"
        f"{'Additional':>12}"
        f"{'Final':>12}"
        f"{'MiB/s':>12}"
    )

    print("-" * 80)

    results = {}

    start = perf_counter()

    for index, chunk_size in enumerate(CHUNK_SIZES):
        # Rotate backend order between chunk sizes.
        offset = index % len(IMPLEMENTATIONS)

        order = (
            IMPLEMENTATIONS[offset:]
            + IMPLEMENTATIONS[:offset]
        )

        for implementation in order:
            result = run_subprocess(
                implementation,
                chunk_size,
            )

            results[
                (implementation, chunk_size)
            ] = result

            print_configuration(result)

    print_comparison(results)
    print_memory_savings(results)
    print_summary(results)

    elapsed = perf_counter() - start

    print()
    print("OVERALL RESULTS")
    print(
        f"Configurations completed: {len(results)}"
    )

    print(
        f"Payload hashes verified: {len(results)}"
    )

    print(f"SHA-256: {EXPECTED_HASH}")
    print("All payload hashes match.")
    print(f"Benchmark time: {elapsed:.2f}s")

    if output_path is not None:
        output_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        report = {
            "platform": sys.platform,
            "python": sys.version,
            "payload_size": PAYLOAD_SIZE,
            "repeats": REPEATS,
            "default_chunk_size": DEFAULT_CHUNK_SIZE,
            "elapsed": elapsed,
            "results": list(results.values()),
        }

        output_path.write_text(
            json.dumps(report, indent=2) + "\n",
            encoding="utf-8",
        )

        print(
            f"JSON report: {output_path}"
        )

    print("NATIVE MEMORY BENCHMARK COMPLETE")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark native cryptographic "
            "throughput and peak RSS."
        )
    )

    parser.add_argument(
        "--worker",
        action="store_true",
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--implementation",
        choices=IMPLEMENTATIONS,
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--chunk-size",
        type=int,
        choices=CHUNK_SIZES,
        help=argparse.SUPPRESS,
    )

    parser.add_argument(
        "--output",
        type=Path,
        help="Optional JSON report destination.",
    )

    args = parser.parse_args()

    if args.worker:
        if (
            args.implementation is None
            or args.chunk_size is None
        ):
            parser.error(
                "Worker mode requires an "
                "implementation and chunk size."
            )

        result = run_worker(
            args.implementation,
            args.chunk_size,
        )

        print(json.dumps(result))
        return

    run_benchmark(args.output)


if __name__ == "__main__":
    main()
