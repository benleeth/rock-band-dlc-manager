import ctypes
import hashlib
import random
import statistics
from collections.abc import Callable
from pathlib import Path
from time import perf_counter

from Cryptodome.Util.strxor import strxor

from rbmanager.vendor.pykg.engine import debug_keystream

NATIVE_DIRECTORY = Path(__file__).resolve().parent

KEY = bytes.fromhex(
    "00112233445566778899aabbccddeeff"
)

FIRST_BLOCK = 12345
MAX_COUNTER = (1 << 64) - 1

PAYLOAD_SIZE = 32 * 1024 * 1024
REPEATS = 5

CHUNK_SIZES = (
    64 * 1024,
    256 * 1024,
    512 * 1024,
    1024 * 1024,
    2 * 1024 * 1024,
    4 * 1024 * 1024,
    8 * 1024 * 1024,
)

EXPECTED_HASH = (
    "56a3bbaf2b365b4734f99241ff9b550b2"
    "d4040b9a5b72481e18b6fee4c23b50c"
)

CryptFunction = Callable[[bytes, int, bytes], bytes]


class NativeBackend:
    def __init__(self, filename: str) -> None:
        self.library = ctypes.CDLL(
            str(NATIVE_DIRECTORY / filename)
        )

        self.keystream_function = (
            self.library.rb_debug_keystream
        )

        self.keystream_function.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint64,
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]

        self.keystream_function.restype = ctypes.c_int

        self.crypt_function = getattr(
            self.library,
            "rb_debug_crypt",
            None,
        )

        if self.crypt_function is not None:
            self.crypt_function.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint64,
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_size_t,
            ]

            self.crypt_function.restype = ctypes.c_int

    @staticmethod
    def validate(
        key: bytes,
        first_block: int,
        size: int,
    ) -> None:
        if len(key) != 16:
            raise ValueError("Key must contain 16 bytes.")

        if not 0 <= first_block <= MAX_COUNTER:
            raise ValueError("Counter is out of range.")

        if size < 0:
            raise ValueError("Size cannot be negative.")

        block_count = (size + 15) // 16

        if (
            block_count
            and block_count - 1 > MAX_COUNTER - first_block
        ):
            raise OverflowError("Counter would overflow.")

    def keystream(
        self,
        key: bytes,
        first_block: int,
        size: int,
    ) -> bytes:
        self.validate(key, first_block, size)

        if size == 0:
            return b""

        output = ctypes.create_string_buffer(size)

        result = self.keystream_function(
            ctypes.c_char_p(key),
            first_block,
            output,
            size,
        )

        if result != 0:
            raise RuntimeError(
                f"Native keystream failed: {result}"
            )

        return output.raw

    def separate_crypt(
        self,
        key: bytes,
        first_block: int,
        data: bytes,
    ) -> bytes:
        keystream = self.keystream(
            key,
            first_block,
            len(data),
        )

        return strxor(data, keystream)

    def fused_crypt(
        self,
        key: bytes,
        first_block: int,
        data: bytes,
    ) -> bytes:
        if self.crypt_function is None:
            raise RuntimeError(
                "Native fused function is unavailable."
            )

        size = len(data)

        self.validate(key, first_block, size)

        if size == 0:
            return b""

        output = ctypes.create_string_buffer(size)

        result = self.crypt_function(
            ctypes.c_char_p(key),
            first_block,
            ctypes.c_char_p(data),
            output,
            size,
        )

        if result != 0:
            raise RuntimeError(
                f"Native crypt failed: {result}"
            )

        return output.raw


def python_crypt(
    key: bytes,
    first_block: int,
    data: bytes,
) -> bytes:
    keystream = debug_keystream(
        key,
        first_block,
        len(data),
    )

    return strxor(data, keystream)


def verify_correctness(
    original: NativeBackend,
    fused: NativeBackend,
) -> int:
    rng = random.Random(12345)

    keys = (
        KEY,
        bytes(16),
        bytes([0xFF]) * 16,
        bytes(range(16)),
    )

    counters = (
        0,
        1,
        255,
        256,
        65535,
        65536,
        (1 << 32) - 1,
        1 << 32,
        MAX_COUNTER - 65535,
    )

    sizes = (
        0,
        1,
        2,
        15,
        16,
        17,
        31,
        32,
        33,
        63,
        64,
        65,
        1024,
        65536,
        256 * 1024 - 1,
        256 * 1024,
        256 * 1024 + 1,
        512 * 1024,
    )

    comparisons = 0

    for key in keys:
        for counter in counters:
            for size in sizes:
                data = rng.randbytes(size)

                expected = python_crypt(
                    key,
                    counter,
                    data,
                )

                results = (
                    original.separate_crypt(
                        key,
                        counter,
                        data,
                    ),
                    fused.separate_crypt(
                        key,
                        counter,
                        data,
                    ),
                    fused.fused_crypt(
                        key,
                        counter,
                        data,
                    ),
                )

                for result in results:
                    if result != expected:
                        raise AssertionError(
                            "Crypt mismatch: "
                            f"counter={counter}, "
                            f"size={size}"
                        )

                    comparisons += 1

                restored = fused.fused_crypt(
                    key,
                    counter,
                    results[2],
                )

                if restored != data:
                    raise AssertionError(
                        "Round-trip mismatch."
                    )

                comparisons += 1

    for size in (1, 15, 16):
        data = rng.randbytes(size)

        expected = python_crypt(
            KEY,
            MAX_COUNTER,
            data,
        )

        actual = fused.fused_crypt(
            KEY,
            MAX_COUNTER,
            data,
        )

        if actual != expected:
            raise AssertionError(
                "Maximum counter mismatch."
            )

        comparisons += 1

    try:
        fused.fused_crypt(
            KEY,
            MAX_COUNTER,
            bytes(17),
        )
    except OverflowError:
        comparisons += 1
    else:
        raise AssertionError(
            "Counter overflow was not rejected."
        )

    return comparisons


def verify_native_errors(
    backend: NativeBackend,
) -> int:
    function = backend.crypt_function

    if function is None:
        raise RuntimeError(
            "Native fused function is unavailable."
        )

    key = ctypes.c_char_p(KEY)
    data = ctypes.create_string_buffer(32)
    output = ctypes.create_string_buffer(32)

    cases = (
        (
            "Null key",
            (None, 0, data, output, 16),
            1,
        ),
        (
            "Null input",
            (key, 0, None, output, 16),
            1,
        ),
        (
            "Null output",
            (key, 0, data, None, 16),
            1,
        ),
        (
            "Zero-length input",
            (key, 0, None, None, 0),
            0,
        ),
        (
            "Counter overflow",
            (key, MAX_COUNTER, data, output, 17),
            2,
        ),
        (
            "Maximum valid counter",
            (key, MAX_COUNTER, data, output, 16),
            0,
        ),
    )

    for description, arguments, expected in cases:
        actual = function(*arguments)

        if actual != expected:
            raise AssertionError(
                f"{description}: expected {expected}, "
                f"received {actual}"
            )

    return len(cases)


def verify_native_buffers(
    backend: NativeBackend,
) -> int:
    function = backend.crypt_function

    if function is None:
        raise RuntimeError(
            "Native fused function is unavailable."
        )

    rng = random.Random(54321)
    comparisons = 0

    for size in (1, 15, 16, 17, 31, 32, 33, 1024):
        data = rng.randbytes(size)

        expected = python_crypt(
            KEY,
            FIRST_BLOCK,
            data,
        )

        # Verify exact in-place processing.
        buffer = ctypes.create_string_buffer(
            data,
            size,
        )

        result = function(
            ctypes.c_char_p(KEY),
            FIRST_BLOCK,
            buffer,
            buffer,
            size,
        )

        if result != 0 or buffer.raw != expected:
            raise AssertionError(
                f"In-place processing failed: {size}"
            )

        comparisons += 1

        # Verify output guard bytes remain intact.
        guard_size = 16
        sentinel = b"\xA5" * guard_size

        guarded = ctypes.create_string_buffer(
            sentinel + bytes(size) + sentinel,
            size + 2 * guard_size,
        )

        destination = ctypes.byref(
            guarded,
            guard_size,
        )

        result = function(
            ctypes.c_char_p(KEY),
            FIRST_BLOCK,
            ctypes.c_char_p(data),
            destination,
            size,
        )

        expected_buffer = (
            sentinel + expected + sentinel
        )

        if (
            result != 0
            or guarded.raw != expected_buffer
        ):
            raise AssertionError(
                f"Guarded output failed: {size}"
            )

        comparisons += 1

    return comparisons


def process_payload(
    function: CryptFunction,
    chunk_size: int,
    *,
    calculate_hash: bool = False,
) -> str | None:
    data = bytes([0xAA]) * chunk_size

    digest = (
        hashlib.sha256()
        if calculate_hash
        else None
    )

    offset = 0

    while offset < PAYLOAD_SIZE:
        size = min(
            chunk_size,
            PAYLOAD_SIZE - offset,
        )

        chunk = (
            data
            if size == chunk_size
            else data[:size]
        )

        result = function(
            KEY,
            FIRST_BLOCK + offset // 16,
            chunk,
        )

        if digest is not None:
            digest.update(result)

        offset += size

    if digest is not None:
        return digest.hexdigest()

    return None


def benchmark(
    functions: dict[str, CryptFunction],
    chunk_size: int,
) -> dict[str, float]:
    timings: dict[str, list[float]] = {
        name: []
        for name in functions
    }

    # Warm up every implementation.
    for function in functions.values():
        process_payload(function, chunk_size)

    # Rotate execution order between repetitions
    # to reduce systematic ordering bias.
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

            timings[name].append(elapsed)

    payload_mib = PAYLOAD_SIZE / (1024 * 1024)

    return {
        name: payload_mib / statistics.median(values)
        for name, values in timings.items()
    }


def main() -> None:
    original = NativeBackend(
        "libdebug_keystream_arm64_full.dylib"
    )

    fused = NativeBackend(
        "libdebug_crypt_arm64.dylib"
    )

    functions: dict[str, CryptFunction] = {
        "Python": python_crypt,
        "ARM64": original.separate_crypt,
        "Separate": fused.separate_crypt,
        "Fused": fused.fused_crypt,
    }

    print("ROCK BAND DLC NATIVE XOR BENCHMARK")
    print(f"Payload: {PAYLOAD_SIZE // (1024 * 1024)} MiB")
    print(f"Repeats: {REPEATS}")
    print("Timing method: median")
    print()

    print("VERIFYING CORRECTNESS...")

    comparisons = verify_correctness(
        original,
        fused,
    )

    error_checks = verify_native_errors(fused)
    buffer_checks = verify_native_buffers(fused)

    print(f"Correctness comparisons: {comparisons}")
    print(f"Native error-path checks: {error_checks}")
    print(f"Native buffer checks: {buffer_checks}")
    print("All correctness checks passed.")
    print()

    print("BENCHMARK RESULTS — MiB/s")

    print(
        f"{'Chunk':>10}"
        f"{'Python':>12}"
        f"{'ARM64':>12}"
        f"{'Separate':>12}"
        f"{'Fused':>12}"
        f"{'Gain':>10}"
    )

    print("-" * 68)

    results: dict[int, dict[str, float]] = {}

    start = perf_counter()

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

        speeds = benchmark(
            functions,
            chunk_size,
        )

        results[chunk_size] = speeds

        gain = (
            speeds["Fused"] / speeds["Separate"] - 1
        ) * 100

        label = f"{chunk_size // 1024} KiB"

        print(
            f"{label:>10}"
            f"{speeds['Python']:>12.2f}"
            f"{speeds['ARM64']:>12.2f}"
            f"{speeds['Separate']:>12.2f}"
            f"{speeds['Fused']:>12.2f}"
            f"{gain:>+9.2f}%"
        )

    default = results[256 * 1024]

    fastest_chunk = max(
        results,
        key=lambda size: results[size]["Fused"],
    )

    fastest_speed = results[fastest_chunk]["Fused"]

    default_gain = (
        default["Fused"] / default["Separate"] - 1
    ) * 100

    original_gain = (
        default["Fused"] / default["ARM64"] - 1
    ) * 100

    print()
    print("OVERALL RESULTS")

    print(
        "Default original ARM64 throughput: "
        f"{default['ARM64']:.2f} MiB/s"
    )

    print(
        "Default separate XOR throughput: "
        f"{default['Separate']:.2f} MiB/s"
    )

    print(
        "Default fused XOR throughput: "
        f"{default['Fused']:.2f} MiB/s"
    )

    print(f"XOR fusion improvement: {default_gain:+.2f}%")

    print(
        "Improvement over original ARM64: "
        f"{original_gain:+.2f}%"
    )

    print(
        "Fastest fused chunk: "
        f"{fastest_chunk // 1024} KiB"
    )

    print(
        "Fastest fused throughput: "
        f"{fastest_speed:.2f} MiB/s"
    )

    print(
        "500 MiB/s stretch target: "
        f"{default['Fused'] / 500 * 100:.2f}%"
    )

    print()
    print(f"SHA-256: {EXPECTED_HASH}")
    print("All payload hashes match.")
    print(f"Benchmark time: {perf_counter() - start:.2f}s")
    print("NATIVE XOR BENCHMARK COMPLETE")


if __name__ == "__main__":
    main()
