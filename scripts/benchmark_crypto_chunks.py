import argparse
import gc
import hashlib
import json
import statistics
import struct
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from Cryptodome.Util.strxor import strxor

from rbmanager.vendor.pykg.engine import debug_keystream

try:
    import resource
except ImportError:
    resource = None


MIB = 1024**2
KIB = 1024

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345

CHUNK_SIZES = (
    64 * KIB,
    256 * KIB,
    512 * KIB,
    MIB,
    2 * MIB,
    4 * MIB,
    8 * MIB,
)

REPEATS = 3
PAYLOAD_SIZE = 32 * MIB


def keystream_join(
    key16: bytes,
    first_block: int,
    nbytes: int,
) -> bytes:
    n = (nbytes + 15) // 16

    buf = bytearray(64)
    buf[0:8] = buf[8:16] = key16[:8]
    buf[16:24] = buf[24:32] = key16[8:16]

    sha1 = hashlib.sha1
    pack_into = struct.pack_into

    blocks = []

    for i in range(n):
        pack_into(">Q", buf, 56, first_block + i)
        blocks.append(sha1(buf).digest()[:16])

    return b"".join(blocks)[:nbytes]


def crypt_original(
    data: bytes,
    first_block: int,
) -> bytes:
    keystream = debug_keystream(
        KEY,
        first_block,
        len(data),
    )

    return (int.from_bytes(data, "big") ^ int.from_bytes(keystream, "big")).to_bytes(
        len(data), "big"
    )


def crypt_hybrid(
    data: bytes,
    first_block: int,
) -> bytes:
    keystream = debug_keystream(
        KEY,
        first_block,
        len(data),
    )

    return strxor(data, keystream)


def crypt_optimized(
    data: bytes,
    first_block: int,
) -> bytes:
    keystream = keystream_join(
        KEY,
        first_block,
        len(data),
    )

    return strxor(data, keystream)


IMPLEMENTATIONS = {
    "original": crypt_original,
    "hybrid": crypt_hybrid,
    "optimized": crypt_optimized,
}


def peak_memory_mib():
    if resource is None:
        return None

    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    if sys.platform == "darwin":
        return usage / MIB

    if sys.platform.startswith("linux"):
        return usage / KIB

    return None


def format_memory(value):
    if value is None:
        return "N/A"

    return f"{value:.2f}"


def process_payload(
    function,
    chunk_size,
    payload_size,
    *,
    verify=False,
):
    data = bytes([0xAA]) * chunk_size
    offset = 0

    digest = hashlib.sha256() if verify else None

    while offset < payload_size:
        size = min(
            chunk_size,
            payload_size - offset,
        )

        chunk = data if size == chunk_size else data[:size]

        result = function(
            chunk,
            FIRST_BLOCK + offset // 16,
        )

        if len(result) != size:
            raise RuntimeError("Unexpected output size.")

        if digest is not None:
            digest.update(result)

        del result

        offset += size

    if digest is not None:
        return digest.hexdigest()

    return None


def run_worker(
    implementation,
    chunk_size,
    payload_size,
    repeats,
):
    function = IMPLEMENTATIONS[implementation]

    gc.collect()

    initial_memory = peak_memory_mib()

    # Warm up using one chunk.
    process_payload(
        function,
        chunk_size,
        chunk_size,
    )

    timings = []

    for _ in range(repeats):
        started = perf_counter()

        process_payload(
            function,
            chunk_size,
            payload_size,
        )

        timings.append(perf_counter() - started)

    elapsed = statistics.median(timings)

    final_memory = peak_memory_mib()

    memory_increase = (
        final_memory - initial_memory
        if final_memory is not None and initial_memory is not None
        else None
    )

    # Verify outside the timed benchmark.
    output_hash = process_payload(
        function,
        chunk_size,
        payload_size,
        verify=True,
    )

    return {
        "implementation": implementation,
        "chunk_size": chunk_size,
        "elapsed": elapsed,
        "throughput": payload_size / MIB / elapsed,
        "initial_memory": initial_memory,
        "peak_memory": final_memory,
        "memory_increase": memory_increase,
        "sha256": output_hash,
    }


def benchmark_configuration(
    implementation,
    chunk_size,
    payload_size,
    repeats,
):
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        implementation,
        "--chunk-size",
        str(chunk_size),
        "--payload-size",
        str(payload_size),
        "--repeats",
        str(repeats),
    ]

    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True,
    )

    return json.loads(completed.stdout)


def print_header():
    print(
        f"{'Chunk':>10}"
        f"{'Implementation':>18}"
        f"{'Time (s)':>12}"
        f"{'MiB/s':>12}"
        f"{'Peak MiB':>12}"
        f"{'RSS +MiB':>12}"
    )

    print("-" * 76)


def print_result(result):
    print(
        f"{result['chunk_size'] / KIB:>7.0f} KiB"
        f"{result['implementation']:>18}"
        f"{result['elapsed']:>12.4f}"
        f"{result['throughput']:>12.2f}"
        f"{format_memory(result['peak_memory']):>12}"
        f"{format_memory(result['memory_increase']):>12}",
        flush=True,
    )


def print_summary(results):
    print("\nBEST CONFIGURATION PER IMPLEMENTATION")

    for implementation in IMPLEMENTATIONS:
        candidates = [result for result in results if result["implementation"] == implementation]

        best = max(
            candidates,
            key=lambda result: result["throughput"],
        )

        print(
            f"{implementation:<12}: "
            f"{best['chunk_size'] / KIB:>5.0f} KiB, "
            f"{best['throughput']:.2f} MiB/s, "
            f"{format_memory(best['peak_memory'])} MiB peak"
        )

    baseline = next(
        result
        for result in results
        if result["implementation"] == "original" and result["chunk_size"] == MIB
    )

    fastest = max(
        results,
        key=lambda result: result["throughput"],
    )

    speedup = fastest["throughput"] / baseline["throughput"]

    print("\nOVERALL RESULTS")
    print(f"Original 1 MiB baseline: {baseline['throughput']:.2f} MiB/s")
    print(f"Fastest configuration: {fastest['implementation']}")
    print(f"Fastest chunk size: {fastest['chunk_size'] / KIB:.0f} KiB")
    print(f"Fastest throughput: {fastest['throughput']:.2f} MiB/s")
    print(f"Fastest peak memory: {format_memory(fastest['peak_memory'])} MiB")
    print(f"Speedup over baseline: {speedup:.2f}x")


def main():
    parser = argparse.ArgumentParser(
        description="Benchmark PKG crypto chunk sizes.",
    )

    parser.add_argument(
        "--worker",
        choices=tuple(IMPLEMENTATIONS),
    )

    parser.add_argument(
        "--chunk-size",
        type=int,
        default=MIB,
    )

    parser.add_argument(
        "--payload-size",
        type=int,
        default=PAYLOAD_SIZE,
    )

    parser.add_argument(
        "--repeats",
        type=int,
        default=REPEATS,
    )

    args = parser.parse_args()

    if args.chunk_size <= 0 or args.chunk_size % 16:
        parser.error("Chunk size must be positive and 16-byte aligned.")

    if args.payload_size <= 0 or args.payload_size % 16:
        parser.error("Payload size must be positive and 16-byte aligned.")

    if args.repeats < 1:
        parser.error("Repeats must be greater than zero.")

    if args.worker:
        result = run_worker(
            args.worker,
            args.chunk_size,
            args.payload_size,
            args.repeats,
        )

        print(json.dumps(result))

        return 0

    print("ROCK BAND DLC CRYPTO CHUNK BENCHMARK")
    print(f"Payload per run: {args.payload_size / MIB:.2f} MiB")
    print(f"Repeats: {args.repeats}")
    print(f"Chunk sizes: {len(CHUNK_SIZES)}")
    print(f"Implementations: {len(IMPLEMENTATIONS)}")
    print(f"Configurations: {len(CHUNK_SIZES) * len(IMPLEMENTATIONS)}")
    print("Memory isolation: separate subprocesses")
    print("Timing method: median")
    print()

    print_header()

    results = []
    expected_hash = None

    started = perf_counter()

    for chunk_size in CHUNK_SIZES:
        for implementation in IMPLEMENTATIONS:
            result = benchmark_configuration(
                implementation,
                chunk_size,
                args.payload_size,
                args.repeats,
            )

            if expected_hash is None:
                expected_hash = result["sha256"]

            if result["sha256"] != expected_hash:
                raise RuntimeError(f"Output mismatch: {implementation}, chunk size={chunk_size}")

            results.append(result)

            print_result(result)

    print_summary(results)

    print("\nCORRECTNESS VERIFICATION")
    print(f"Configurations verified: {len(results)}")
    print(f"SHA-256: {expected_hash}")
    print("All configuration outputs match.")

    elapsed = perf_counter() - started

    print(f"\nTotal benchmark time: {elapsed:.2f}s")
    print("CRYPTO CHUNK BENCHMARK COMPLETE")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
