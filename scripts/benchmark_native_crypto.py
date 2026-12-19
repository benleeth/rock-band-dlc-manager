import hashlib
import platform
import statistics
import sys
import time
from collections.abc import Callable

from rbmanager import _native_crypto
from rbmanager.crypto import (
    NativeCryptoBackend,
    PythonCryptoBackend,
    get_backend,
)
from rbmanager.vendor.pykg.engine import (
    PKG_RELEASE_TYPE_DEBUG,
    crypt_stream,
)

MIB = 1024 * 1024

PAYLOAD_SIZE = 32 * MIB
REPEATS = 9

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345

EXPECTED_SHA256 = (
    "56a3bbaf2b365b4734f99241ff9b550b2"
    "d4040b9a5b72481e18b6fee4c23b50c"
)

CHUNK_SIZES = [
    64 * 1024,
    256 * 1024,
    512 * 1024,
    MIB,
    2 * MIB,
    4 * MIB,
    8 * MIB,
]

DEFAULT_CHUNK_SIZE = 256 * 1024

CryptFunction = Callable[[bytes, int, bytes], bytes]


def format_size(size: int) -> str:
    if size >= MIB:
        return f"{size // MIB} MiB"

    return f"{size // 1024} KiB"


def engine_crypt(
    key: bytes,
    first_block: int,
    data: bytes,
) -> bytes:
    header = {
        "release_type": PKG_RELEASE_TYPE_DEBUG,
        "qa_digest": key,
    }

    return crypt_stream(
        header,
        data,
        first_block * 16,
    )


def benchmark_once(
    operation: CryptFunction,
    payload: bytes,
    output: bytearray,
    chunk_size: int,
) -> float:
    start = time.perf_counter()

    for offset in range(
        0,
        len(payload),
        chunk_size,
    ):
        chunk = payload[offset:offset + chunk_size]

        result = operation(
            KEY,
            FIRST_BLOCK + offset // 16,
            chunk,
        )

        output[offset:offset + len(chunk)] = result

    elapsed = time.perf_counter() - start

    digest = hashlib.sha256(output).hexdigest()

    if digest != EXPECTED_SHA256:
        raise RuntimeError(
            f"Output hash mismatch: {digest}"
        )

    return len(payload) / MIB / elapsed


def coefficient_of_variation(
    measurements: list[float],
) -> float:
    return (
        statistics.stdev(measurements)
        / statistics.mean(measurements)
        * 100
    )


def main() -> None:
    started = time.perf_counter()

    fallback = PythonCryptoBackend()
    native = NativeCryptoBackend()
    active = get_backend()

    if not active.is_native:
        raise RuntimeError(
            "Native acceleration is not active."
        )

    if active.name != native.name:
        raise RuntimeError(
            "Native backend selection mismatch."
        )

    operations: dict[str, CryptFunction] = {
        "Python": fallback.debug_crypt,
        "Extension": _native_crypto.debug_crypt,
        "Adapter": native.debug_crypt,
        "Engine": engine_crypt,
    }

    payload = b"\xaa" * PAYLOAD_SIZE
    output = bytearray(PAYLOAD_SIZE)

    timed_measurements = 0
    verified_hashes = 0

    results: dict[
        int,
        dict[str, list[float]],
    ] = {}

    print("ROCK BAND DLC PYTHON NATIVE CRYPTO BENCHMARK")
    print()
    print(f"Architecture: {platform.machine()}")
    print(f"Python: {platform.python_version()}")
    print(f"Native backend: {active.name}")
    print(f"Payload: {PAYLOAD_SIZE // MIB} MiB")
    print(f"Repeats: {REPEATS}")
    print(f"Chunk sizes: {len(CHUNK_SIZES)}")
    print(f"Expected SHA-256: {EXPECTED_SHA256}")
    print("Throughput units: MiB/s")
    print()

    for chunk_size in CHUNK_SIZES:
        measurements: dict[str, list[float]] = {
            name: []
            for name in operations
        }

        names = list(operations)

        print(f"BENCHMARKING: {format_size(chunk_size)}")

        for operation in operations.values():
            benchmark_once(
                operation,
                payload,
                output,
                chunk_size,
            )

            verified_hashes += 1

        for repeat in range(REPEATS):
            rotation = repeat % len(names)

            order = (
                names[rotation:]
                + names[:rotation]
            )

            for name in order:
                throughput = benchmark_once(
                    operations[name],
                    payload,
                    output,
                    chunk_size,
                )

                measurements[name].append(throughput)

                timed_measurements += 1
                verified_hashes += 1

            print(
                f"  Repeat {repeat + 1}/{REPEATS}: "
                + ", ".join(
                    f"{name}={measurements[name][-1]:.2f}"
                    for name in names
                )
            )

        results[chunk_size] = measurements

        print()

    print("MEDIAN THROUGHPUT")
    print()

    print(
        f"{'Chunk':>8}"
        f"{'Python':>12}"
        f"{'Extension':>12}"
        f"{'Adapter':>12}"
        f"{'Engine':>12}"
        f"{'Speedup':>12}"
    )

    print("-" * 68)

    for chunk_size, measurements in results.items():
        medians = {
            name: statistics.median(values)
            for name, values in measurements.items()
        }

        speedup = medians["Engine"] / medians["Python"]

        print(
            f"{format_size(chunk_size):>8}"
            f"{medians['Python']:>12.2f}"
            f"{medians['Extension']:>12.2f}"
            f"{medians['Adapter']:>12.2f}"
            f"{medians['Engine']:>12.2f}"
            f"{speedup:>11.2f}x"
        )

    print()
    print("COEFFICIENT OF VARIATION")
    print()

    print(
        f"{'Chunk':>8}"
        f"{'Python':>12}"
        f"{'Extension':>12}"
        f"{'Adapter':>12}"
        f"{'Engine':>12}"
    )

    print("-" * 56)

    for chunk_size, measurements in results.items():
        variations = {
            name: coefficient_of_variation(values)
            for name, values in measurements.items()
        }

        print(
            f"{format_size(chunk_size):>8}"
            f"{variations['Python']:>11.2f}%"
            f"{variations['Extension']:>11.2f}%"
            f"{variations['Adapter']:>11.2f}%"
            f"{variations['Engine']:>11.2f}%"
        )

    default = {
        name: statistics.median(values)
        for name, values in results[
            DEFAULT_CHUNK_SIZE
        ].items()
    }

    adapter_overhead = (
        default["Extension"] / default["Adapter"] - 1
    ) * 100

    engine_overhead = (
        default["Extension"] / default["Engine"] - 1
    ) * 100

    print()
    print("DEFAULT CHUNK SIZE: 256 KiB")
    print()

    for name, throughput in default.items():
        print(f"{name}: {throughput:.2f} MiB/s")

    print()
    print(f"Adapter overhead: {adapter_overhead:.2f}%")
    print(f"Engine overhead: {engine_overhead:.2f}%")

    print(
        "Engine speedup over Python: "
        f"{default['Engine'] / default['Python']:.2f}x"
    )

    print()
    print("OVERALL RESULTS")
    print(f"Timed measurements: {timed_measurements}")
    print(f"Output hashes verified: {verified_hashes}")
    print(
        f"Elapsed time: "
        f"{time.perf_counter() - started:.2f}s"
    )
    print("All output hashes matched.")
    print("PYTHON NATIVE CRYPTO BENCHMARK COMPLETE")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Benchmark interrupted.")
