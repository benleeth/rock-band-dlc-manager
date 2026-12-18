import hashlib
import statistics
import struct
from time import perf_counter

from Cryptodome.Util.strxor import strxor

from rbmanager.vendor.pykg.engine import debug_keystream

MIB = 1024**2
KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345
REPEATS = 5


def keystream_state_copy(
    key16: bytes,
    first_block: int,
    nbytes: int,
) -> bytes:
    n = (nbytes + 15) // 16

    prefix = key16[:8] * 2 + key16[8:16] * 2 + bytes(24)

    base = hashlib.sha1(prefix)
    copy = base.copy
    pack = struct.pack

    out = bytearray(n * 16)

    for i in range(n):
        digest = copy()
        digest.update(pack(">Q", first_block + i))
        out[i * 16 : (i + 1) * 16] = digest.digest()[:16]

    return bytes(out[:nbytes])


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


def xor_integer(data: bytes, keystream: bytes) -> bytes:
    return (int.from_bytes(data, "big") ^ int.from_bytes(keystream, "big")).to_bytes(
        len(data), "big"
    )


def benchmark(function, *args):
    # Warm-up invocation.
    function(*args)

    timings = []

    for _ in range(REPEATS):
        started = perf_counter()
        function(*args)
        timings.append(perf_counter() - started)

    return statistics.median(timings)


def print_result(name, elapsed, size, baseline):
    throughput = size / MIB / elapsed
    speedup = baseline / elapsed

    print(f"{name:<24}{elapsed:>10.6f}s{throughput:>12.2f} MiB/s{speedup:>9.2f}x")


def verify_correctness():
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
    )

    counters = (
        0,
        1,
        255,
        256,
        65535,
        65536,
        2**32,
        2**64 - 4096,
    )

    keys = (
        KEY,
        bytes(16),
        bytes([255]) * 16,
        bytes(range(16)),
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

                for candidate in (
                    keystream_state_copy,
                    keystream_join,
                ):
                    actual = candidate(
                        key,
                        counter,
                        size,
                    )

                    if actual != expected:
                        raise RuntimeError(
                            f"Keystream mismatch: "
                            f"{candidate.__name__}, "
                            f"counter={counter}, size={size}"
                        )

                    comparisons += 1

    for size in sizes:
        data = bytes([0xAA]) * size
        keystream = bytes([0x55]) * size

        if xor_integer(data, keystream) != strxor(
            data,
            keystream,
        ):
            raise RuntimeError(f"XOR mismatch: size={size}")

        comparisons += 1

    print(f"Correctness comparisons: {comparisons:,}")
    print("All candidate outputs match the baseline.")


def benchmark_keystream():
    print("\nKEYSTREAM GENERATION")

    for size in (256 * 1024, MIB, 4 * MIB):
        print(f"\nPayload size: {size / MIB:.2f} MiB")

        baseline = benchmark(
            debug_keystream,
            KEY,
            FIRST_BLOCK,
            size,
        )

        print_result(
            "Original",
            baseline,
            size,
            baseline,
        )

        for name, function in (
            ("SHA-1 state copy", keystream_state_copy),
            ("List + join", keystream_join),
        ):
            elapsed = benchmark(
                function,
                KEY,
                FIRST_BLOCK,
                size,
            )

            print_result(
                name,
                elapsed,
                size,
                baseline,
            )


def benchmark_xor():
    print("\nXOR PROCESSING")

    for size in (256 * 1024, MIB, 4 * MIB):
        print(f"\nPayload size: {size / MIB:.2f} MiB")

        data = bytes([0xAA]) * size
        keystream = bytes([0x55]) * size

        baseline = benchmark(
            xor_integer,
            data,
            keystream,
        )

        print_result(
            "Integer XOR",
            baseline,
            size,
            baseline,
        )

        elapsed = benchmark(
            strxor,
            data,
            keystream,
        )

        print_result(
            "PyCryptodome strxor",
            elapsed,
            size,
            baseline,
        )


def main():
    print("ROCK BAND DLC CRYPTOGRAPHIC BENCHMARK")
    print(f"Iterations per benchmark: {REPEATS}")
    print("Timing method: median")

    print("\nCORRECTNESS VERIFICATION")
    verify_correctness()

    benchmark_keystream()
    benchmark_xor()

    print("\nCRYPTOGRAPHIC BENCHMARK COMPLETE")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
