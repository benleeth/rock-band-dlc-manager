import statistics
from time import perf_counter

from benchmark_xor import (
    CHUNK_SIZES,
    EXPECTED_HASH,
    PAYLOAD_SIZE,
    CryptFunction,
    NativeBackend,
    process_payload,
    verify_correctness,
    verify_native_buffers,
    verify_native_errors,
)

REPEATS = 9
DEFAULT_CHUNK_SIZE = 256 * 1024


def benchmark(
    functions: dict[str, CryptFunction],
    chunk_size: int,
) -> dict[str, list[float]]:
    samples: dict[str, list[float]] = {
        name: [] for name in functions
    }

    payload_mib = PAYLOAD_SIZE / (1024 * 1024)

    for function in functions.values():
        process_payload(function, chunk_size)

    names = list(functions)

    for repeat in range(REPEATS):
        start_index = repeat % len(names)

        order = (
            names[start_index:]
            + names[:start_index]
        )

        for name in order:
            start = perf_counter()

            process_payload(
                functions[name],
                chunk_size,
            )

            elapsed = perf_counter() - start

            samples[name].append(
                payload_mib / elapsed
            )

    return samples


def coefficient_of_variation(
    samples: list[float],
) -> float:
    return (
        statistics.stdev(samples)
        / statistics.mean(samples)
        * 100
    )


def percentage_change(
    current: float,
    baseline: float,
) -> float:
    return (current / baseline - 1) * 100


def main() -> None:
    experimental = NativeBackend(
        "libdebug_crypt_arm64.dylib"
    )

    production = NativeBackend(
        "libdebug_crypt_arm64_production.dylib"
    )

    functions: dict[str, CryptFunction] = {
        "Experimental": experimental.fused_crypt,
        "Separate": production.separate_crypt,
        "Fused": production.fused_crypt,
    }

    print("PRODUCTION ARM64 REGRESSION BENCHMARK")
    print(f"Payload: {PAYLOAD_SIZE // (1024 * 1024)} MiB")
    print(f"Repeats: {REPEATS}")
    print("Timing method: median")
    print("Execution order: rotating")
    print()

    start = perf_counter()

    print("VERIFYING CORRECTNESS...")

    comparisons = verify_correctness(
        experimental,
        production,
    )

    # Reverse the backend roles to validate the
    # experimental fused function against Python too.
    comparisons += verify_correctness(
        production,
        experimental,
    )

    error_checks = (
        verify_native_errors(experimental)
        + verify_native_errors(production)
    )

    buffer_checks = (
        verify_native_buffers(experimental)
        + verify_native_buffers(production)
    )

    print(f"Correctness comparisons: {comparisons}")
    print(f"Native error-path checks: {error_checks}")
    print(f"Native buffer checks: {buffer_checks}")
    print("All correctness checks passed.")
    print()

    print("BENCHMARK RESULTS — MiB/s")

    print(
        f"{'Chunk':>10}"
        f"{'Experimental':>15}"
        f"{'Separate':>12}"
        f"{'Fused':>12}"
        f"{'Change':>11}"
    )

    print("-" * 60)

    results: dict[int, dict[str, float]] = {}
    default_samples: dict[str, list[float]] = {}
    hash_checks = 0

    for chunk_size in CHUNK_SIZES:
        for name, function in functions.items():
            actual_hash = process_payload(
                function,
                chunk_size,
                calculate_hash=True,
            )

            if actual_hash != EXPECTED_HASH:
                raise AssertionError(
                    f"Payload hash mismatch: {name}, "
                    f"chunk={chunk_size}"
                )

            hash_checks += 1

        samples = benchmark(
            functions,
            chunk_size,
        )

        speeds = {
            name: statistics.median(values)
            for name, values in samples.items()
        }

        results[chunk_size] = speeds

        if chunk_size == DEFAULT_CHUNK_SIZE:
            default_samples = samples

        change = percentage_change(
            speeds["Fused"],
            speeds["Experimental"],
        )

        label = f"{chunk_size // 1024} KiB"

        print(
            f"{label:>10}"
            f"{speeds['Experimental']:>15.2f}"
            f"{speeds['Separate']:>12.2f}"
            f"{speeds['Fused']:>12.2f}"
            f"{change:>+10.2f}%"
        )

    default = results[DEFAULT_CHUNK_SIZE]

    production_change = percentage_change(
        default["Fused"],
        default["Experimental"],
    )

    fusion_gain = percentage_change(
        default["Fused"],
        default["Separate"],
    )

    fastest_chunk = max(
        results,
        key=lambda size: results[size]["Fused"],
    )

    fastest_speed = results[fastest_chunk]["Fused"]

    print()
    print("DEFAULT CHUNK STATISTICS — 256 KiB")

    for name, values in default_samples.items():
        median = statistics.median(values)
        cv = coefficient_of_variation(values)

        print(
            f"{name:14s}: {median:8.2f} MiB/s "
            f"(min={min(values):.2f}, "
            f"max={max(values):.2f}, "
            f"CV={cv:.2f}%)"
        )

    print()
    print("OVERALL RESULTS")

    print(
        "Experimental fused throughput: "
        f"{default['Experimental']:.2f} MiB/s"
    )

    print(
        "Production separate throughput: "
        f"{default['Separate']:.2f} MiB/s"
    )

    print(
        "Production fused throughput: "
        f"{default['Fused']:.2f} MiB/s"
    )

    print(
        "Production performance change: "
        f"{production_change:+.2f}%"
    )

    print(
        "Production XOR fusion improvement: "
        f"{fusion_gain:+.2f}%"
    )

    print(
        "Fastest production fused chunk: "
        f"{fastest_chunk // 1024} KiB"
    )

    print(
        "Fastest production fused throughput: "
        f"{fastest_speed:.2f} MiB/s"
    )

    print(
        "250 MiB/s reference target: "
        f"{default['Fused'] / 250 * 100:.2f}%"
    )

    print(
        "500 MiB/s stretch target: "
        f"{default['Fused'] / 500 * 100:.2f}%"
    )

    print()
    print(f"SHA-256: {EXPECTED_HASH}")
    print(f"Payload hash checks: {hash_checks}")
    print("All payload hashes match.")

    timed_runs = (
        len(CHUNK_SIZES)
        * len(functions)
        * REPEATS
    )

    print(f"Timed benchmark runs: {timed_runs}")
    print(f"Benchmark time: {perf_counter() - start:.2f}s")
    print("PRODUCTION ARM64 REGRESSION BENCHMARK COMPLETE")


if __name__ == "__main__":
    main()
