import ctypes
import hashlib
import os
import statistics
from pathlib import Path
from time import perf_counter

from Cryptodome.Util.strxor import strxor

from rbmanager.vendor.pykg.engine import debug_keystream

MIB = 1024**2
KIB = 1024

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345

MAX_COUNTER = 2**64 - 1

CHUNK_SIZES = (
    64 * KIB,
    256 * KIB,
    512 * KIB,
    MIB,
    2 * MIB,
    4 * MIB,
    8 * MIB,
)

PAYLOAD_SIZE = 32 * MIB
REPEATS = 5

LIBRARY_PATH = Path(__file__).resolve().parent / os.environ.get(
    "RB_NATIVE_LIBRARY",
    "libdebug_keystream.dylib",
)

LIBRARY = ctypes.CDLL(str(LIBRARY_PATH))

NATIVE_FUNCTION = LIBRARY.rb_debug_keystream

NATIVE_FUNCTION.argtypes = (
    ctypes.c_void_p,
    ctypes.c_uint64,
    ctypes.c_void_p,
    ctypes.c_size_t,
)

NATIVE_FUNCTION.restype = ctypes.c_int


def native_keystream(
    key: bytes,
    first_block: int,
    size: int,
) -> bytes:
    if len(key) != 16:
        raise ValueError("Key must contain exactly 16 bytes.")

    if not 0 <= first_block <= MAX_COUNTER:
        raise ValueError("Counter is outside the uint64 range.")

    if size < 0:
        raise ValueError("Size cannot be negative.")

    if size == 0:
        return b""

    block_count = (size + 15) // 16

    if block_count - 1 > MAX_COUNTER - first_block:
        raise OverflowError("Keystream counter overflow.")

    key_buffer = ctypes.create_string_buffer(
        key,
        len(key),
    )

    output = ctypes.create_string_buffer(size)

    status = NATIVE_FUNCTION(
        key_buffer,
        first_block,
        output,
        size,
    )

    if status != 0:
        raise RuntimeError(f"Native keystream failed with status {status}.")

    return output.raw


def python_crypt(data, first_block):
    keystream = debug_keystream(
        KEY,
        first_block,
        len(data),
    )

    return strxor(data, keystream)


def native_crypt(data, first_block):
    keystream = native_keystream(
        KEY,
        first_block,
        len(data),
    )

    return strxor(data, keystream)


def verify_correctness():
    keys = (
        KEY,
        bytes(16),
        bytes([255]) * 16,
        bytes(range(16)),
    )

    counters = (
        0,
        1,
        255,
        256,
        65535,
        65536,
        2**32,
        MAX_COUNTER - 65535,
    )

    sizes = (
        0,
        1,
        15,
        16,
        17,
        31,
        32,
        33,
        1024,
        65536,
        256 * KIB - 1,
        256 * KIB,
        256 * KIB + 1,
        512 * KIB,
    )

    comparisons = 0

    for key in keys:
        for counter in counters:
            for size in sizes:
                expected = debug_keystream(
                    key,
                    counter,
                    size,
                )

                actual = native_keystream(
                    key,
                    counter,
                    size,
                )

                if actual != expected:
                    raise RuntimeError(
                        f"Keystream mismatch: key={key.hex()}, counter={counter}, size={size}"
                    )

                comparisons += 1

    expected = debug_keystream(
        KEY,
        MAX_COUNTER,
        16,
    )

    actual = native_keystream(
        KEY,
        MAX_COUNTER,
        16,
    )

    if actual != expected:
        raise RuntimeError("Maximum counter mismatch.")

    comparisons += 1

    try:
        native_keystream(
            KEY,
            MAX_COUNTER,
            17,
        )
    except OverflowError:
        comparisons += 1
    else:
        raise RuntimeError("Counter overflow was not rejected.")

    print(f"Correctness comparisons: {comparisons}")
    print("All correctness checks passed.")


def process_payload(
    function,
    chunk_size,
    *,
    verify=False,
):
    data = bytes([0xAA]) * chunk_size
    offset = 0

    digest = hashlib.sha256() if verify else None

    while offset < PAYLOAD_SIZE:
        size = min(
            chunk_size,
            PAYLOAD_SIZE - offset,
        )

        chunk = data if size == chunk_size else data[:size]

        result = function(
            chunk,
            FIRST_BLOCK + offset // 16,
        )

        if len(result) != size:
            raise RuntimeError("Output size mismatch.")

        if digest is not None:
            digest.update(result)

        del result

        offset += size

    if digest is not None:
        return digest.hexdigest()

    return None


def benchmark(function, chunk_size):
    process_payload(function, chunk_size)

    timings = []

    for _ in range(REPEATS):
        started = perf_counter()

        process_payload(
            function,
            chunk_size,
        )

        timings.append(perf_counter() - started)

    elapsed = statistics.median(timings)
    throughput = PAYLOAD_SIZE / MIB / elapsed

    return elapsed, throughput


def main():
    print("ROCK BAND DLC NATIVE CRYPTO BENCHMARK")
    print(f"Library: {LIBRARY_PATH.name}")
    print(f"Payload: {PAYLOAD_SIZE / MIB:.0f} MiB")
    print(f"Repeats: {REPEATS}")
    print("Timing method: median")

    print("\nVERIFYING CORRECTNESS...")
    verify_correctness()

    print("\nBENCHMARK RESULTS")

    print(f"{'Chunk':>10}{'Python MiB/s':>16}{'Native MiB/s':>16}{'Speedup':>12}")

    print("-" * 54)

    expected_hash = None
    results = []

    started = perf_counter()

    for chunk_size in CHUNK_SIZES:
        python_hash = process_payload(
            python_crypt,
            chunk_size,
            verify=True,
        )

        native_hash = process_payload(
            native_crypt,
            chunk_size,
            verify=True,
        )

        if expected_hash is None:
            expected_hash = python_hash

        if python_hash != expected_hash or native_hash != expected_hash:
            raise RuntimeError(f"Payload hash mismatch at {chunk_size} bytes.")

        _, python_speed = benchmark(
            python_crypt,
            chunk_size,
        )

        _, native_speed = benchmark(
            native_crypt,
            chunk_size,
        )

        speedup = native_speed / python_speed

        results.append(
            (
                chunk_size,
                python_speed,
                native_speed,
                speedup,
            )
        )

        print(
            f"{chunk_size / KIB:>7.0f} KiB"
            f"{python_speed:>16.2f}"
            f"{native_speed:>16.2f}"
            f"{speedup:>11.2f}x",
            flush=True,
        )

    fastest = max(
        results,
        key=lambda result: result[2],
    )

    default = next(result for result in results if result[0] == 256 * KIB)

    print("\nOVERALL RESULTS")

    print(f"Fastest native chunk: {fastest[0] / KIB:.0f} KiB")

    print(f"Fastest native throughput: {fastest[2]:.2f} MiB/s")

    print(f"Default chunk native throughput: {default[2]:.2f} MiB/s")

    print(f"Default chunk speedup: {default[3]:.2f}x")

    print(f"250 MiB/s target: {default[2] / 250 * 100:.2f}%")

    print(f"\nSHA-256: {expected_hash}")
    print("All payload hashes match.")

    elapsed = perf_counter() - started

    print(f"Benchmark time: {elapsed:.2f}s")
    print("NATIVE CRYPTO BENCHMARK COMPLETE")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
