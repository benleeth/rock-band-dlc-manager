
import ctypes
import hashlib
import statistics
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from Cryptodome.Util.strxor import strxor

from rbmanager.vendor.pykg.engine import debug_keystream

NATIVE_DIR = Path(__file__).resolve().parent

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345
MAX_COUNTER = (1 << 64) - 1

PAYLOAD_SIZE = 32 * 1024 * 1024
DEFAULT_CHUNK_SIZE = 256 * 1024
REPEATS = 9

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
    "56a3bbaf2b365b4734f99241ff9b550b2d"
    "4040b9a5b72481e18b6fee4c23b50c"
)

CryptFunction = Callable[[bytes, int, bytes], bytes]


class NativeBackend:
    def __init__(self, filename: str):
        self.path = NATIVE_DIR / filename

        if not self.path.is_file():
            raise FileNotFoundError(self.path)

        self.library = ctypes.CDLL(str(self.path))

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

        if block_count and (
            block_count - 1 > MAX_COUNTER - first_block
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

        status = self.keystream_function(
            ctypes.c_char_p(key),
            first_block,
            output,
            size,
        )

        if status != 0:
            raise RuntimeError(
                f"Native keystream error: {status}"
            )

        return output.raw

    def separate_crypt(
        self,
        key: bytes,
        first_block: int,
        data: bytes,
    ) -> bytes:
        return strxor(
            data,
            self.keystream(
                key,
                first_block,
                len(data),
            ),
        )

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

        status = self.crypt_function(
            ctypes.c_char_p(key),
            first_block,
            ctypes.c_char_p(data),
            output,
            size,
        )

        if status != 0:
            raise RuntimeError(
                f"Native fused crypt error: {status}"
            )

        return output.raw


@dataclass(frozen=True, slots=True)
class Implementation:
    name: str
    crypt: CryptFunction


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    name: str
    chunk_size: int
    samples: tuple[float, ...]

    @property
    def median(self) -> float:
        return statistics.median(self.samples)

    @property
    def minimum(self) -> float:
        return min(self.samples)

    @property
    def maximum(self) -> float:
        return max(self.samples)

    @property
    def variation(self) -> float:
        mean = statistics.mean(self.samples)

        if mean == 0:
            return 0.0

        return statistics.pstdev(self.samples) / mean * 100


def load_implementations() -> list[Implementation]:
    rolling = NativeBackend(
        "libdebug_keystream_avx2_rolling.dylib"
    )

    fused = NativeBackend(
        "libdebug_crypt_avx2.dylib"
    )

    if fused.crypt_function is None:
        raise RuntimeError(
            "Fused library does not export rb_debug_crypt."
        )

    return [
        Implementation(
            "Rolling",
            rolling.separate_crypt,
        ),
        Implementation(
            "Separate",
            fused.separate_crypt,
        ),
        Implementation(
            "Fused",
            fused.fused_crypt,
        ),
    ]


def verify_correctness(
    implementations: list[Implementation],
) -> int:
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
        (1 << 31) - 4,
        (1 << 32) - 4,
        1 << 32,
        (1 << 63) - 4,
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
        127,
        128,
        129,
        255,
        256,
        257,
        1024,
        64 * 1024,
        256 * 1024,
    )

    comparisons = 0
    pattern = bytes(range(256))

    for key in keys:
        for counter in counters:
            for size in sizes:
                data = (
                    pattern * ((size + 255) // 256)
                )[:size]

                expected = strxor(
                    data,
                    debug_keystream(
                        key,
                        counter,
                        size,
                    ),
                )

                for implementation in implementations:
                    actual = implementation.crypt(
                        key,
                        counter,
                        data,
                    )

                    if actual != expected:
                        raise AssertionError(
                            f"{implementation.name}: "
                            f"ciphertext mismatch, "
                            f"key={key.hex()}, "
                            f"counter={counter}, "
                            f"size={size}"
                        )

                    comparisons += 1

                    decrypted = implementation.crypt(
                        key,
                        counter,
                        actual,
                    )

                    if decrypted != data:
                        raise AssertionError(
                            f"{implementation.name}: "
                            f"round-trip mismatch, "
                            f"counter={counter}, "
                            f"size={size}"
                        )

                    comparisons += 1

    data = bytes(range(16))

    expected = strxor(
        data,
        debug_keystream(
            KEY,
            MAX_COUNTER,
            len(data),
        ),
    )

    for implementation in implementations:
        actual = implementation.crypt(
            KEY,
            MAX_COUNTER,
            data,
        )

        if actual != expected:
            raise AssertionError(
                f"{implementation.name}: "
                "maximum counter mismatch"
            )

        comparisons += 1

        try:
            implementation.crypt(
                KEY,
                MAX_COUNTER,
                bytes(17),
            )
        except OverflowError:
            comparisons += 1
        else:
            raise AssertionError(
                f"{implementation.name}: "
                "counter overflow not rejected"
            )

    return comparisons


def process_payload(
    implementation: Implementation,
    chunk_size: int,
    *,
    verify: bool = False,
) -> str | None:
    data = bytes([0xAA]) * chunk_size
    digest = hashlib.sha256() if verify else None

    offset = 0

    while offset < PAYLOAD_SIZE:
        size = min(
            chunk_size,
            PAYLOAD_SIZE - offset,
        )

        chunk = data if size == chunk_size else data[:size]

        encrypted = implementation.crypt(
            KEY,
            FIRST_BLOCK + offset // 16,
            chunk,
        )

        if digest is not None:
            digest.update(encrypted)

        offset += size

    if digest is not None:
        return digest.hexdigest()

    return None


def verify_payloads(
    implementations: list[Implementation],
) -> int:
    comparisons = 0

    for implementation in implementations:
        for chunk_size in CHUNK_SIZES:
            actual = process_payload(
                implementation,
                chunk_size,
                verify=True,
            )

            if actual != EXPECTED_HASH:
                raise AssertionError(
                    f"{implementation.name}: "
                    f"payload hash mismatch "
                    f"at chunk size {chunk_size}"
                )

            comparisons += 1

        print(f"  {implementation.name}: passed")

    return comparisons


def benchmark_chunk(
    implementations: list[Implementation],
    chunk_size: int,
) -> list[BenchmarkResult]:
    samples: dict[str, list[float]] = {
        implementation.name: []
        for implementation in implementations
    }

    for implementation in implementations:
        process_payload(
            implementation,
            chunk_size,
        )

    for repeat in range(REPEATS):
        start_index = repeat % len(implementations)

        order = (
            implementations[start_index:]
            + implementations[:start_index]
        )

        for implementation in order:
            start = perf_counter()

            process_payload(
                implementation,
                chunk_size,
            )

            elapsed = perf_counter() - start

            throughput = (
                PAYLOAD_SIZE / (1024 * 1024)
            ) / elapsed

            samples[implementation.name].append(
                throughput
            )

    return [
        BenchmarkResult(
            name=implementation.name,
            chunk_size=chunk_size,
            samples=tuple(
                samples[implementation.name]
            ),
        )
        for implementation in implementations
    ]


def print_chunk_results(
    results: list[BenchmarkResult],
) -> None:
    baseline = next(
        result.median
        for result in results
        if result.name == "Rolling"
    )

    print(
        f"{'Implementation':<16}"
        f"{'Median':>10}"
        f"{'Min':>10}"
        f"{'Max':>10}"
        f"{'CV %':>9}"
        f"{'Change %':>11}"
    )

    print("-" * 66)

    for result in results:
        change = (
            result.median / baseline - 1
        ) * 100

        print(
            f"{result.name:<16}"
            f"{result.median:>10.2f}"
            f"{result.minimum:>10.2f}"
            f"{result.maximum:>10.2f}"
            f"{result.variation:>9.2f}"
            f"{change:>+11.2f}"
        )


def print_summary(
    results: list[BenchmarkResult],
) -> None:
    defaults = [
        result
        for result in results
        if result.chunk_size == DEFAULT_CHUNK_SIZE
    ]

    by_name = {
        result.name: result
        for result in defaults
    }

    rolling = by_name["Rolling"]
    separate = by_name["Separate"]
    fused = by_name["Fused"]

    shared_change = (
        separate.median / rolling.median - 1
    ) * 100

    fusion_change = (
        fused.median / separate.median - 1
    ) * 100

    net_change = (
        fused.median / rolling.median - 1
    ) * 100

    fastest = max(
        results,
        key=lambda result: result.median,
    )

    fastest_fused = max(
        (
            result
            for result in results
            if result.name == "Fused"
        ),
        key=lambda result: result.median,
    )

    winner = max(
        defaults,
        key=lambda result: result.median,
    )

    print("\nDEFAULT CHUNK RESULTS")
    print_chunk_results(defaults)

    print("\nISOLATED PERFORMANCE CHANGES")

    print(
        "Shared implementation change: "
        f"{shared_change:+.2f}%"
    )

    print(
        "Native XOR fusion change: "
        f"{fusion_change:+.2f}%"
    )

    print(
        "Net fused change vs rolling: "
        f"{net_change:+.2f}%"
    )

    print("\nOVERALL RESULTS")
    print(f"Default winner: {winner.name}")

    print(
        f"Default winning throughput: "
        f"{winner.median:.2f} MiB/s"
    )

    print(
        f"Default fused throughput: "
        f"{fused.median:.2f} MiB/s"
    )

    print(
        f"Default fused variation: "
        f"{fused.variation:.2f}%"
    )

    print(
        f"Fastest configuration: {fastest.name}, "
        f"{fastest.chunk_size // 1024} KiB"
    )

    print(
        f"Peak median throughput: "
        f"{fastest.median:.2f} MiB/s"
    )

    print(
        f"Fastest fused chunk: "
        f"{fastest_fused.chunk_size // 1024} KiB"
    )

    print(
        f"Peak fused throughput: "
        f"{fastest_fused.median:.2f} MiB/s"
    )

    print(
        f"250 MiB/s target: "
        f"{fused.median / 250 * 100:.2f}%"
    )

    print(
        f"500 MiB/s stretch target: "
        f"{fused.median / 500 * 100:.2f}%"
    )


def main() -> None:
    start = perf_counter()

    implementations = load_implementations()

    if REPEATS % len(implementations) != 0:
        raise ValueError(
            "Repetitions must be divisible by "
            "implementation count."
        )

    print("ROCK BAND DLC CONTROLLED AVX2 XOR BENCHMARK")
    print(f"Implementations: {len(implementations)}")
    print(f"Payload: {PAYLOAD_SIZE // (1024 * 1024)} MiB")
    print(f"Chunk configurations: {len(CHUNK_SIZES)}")
    print(f"Repeats: {REPEATS}")
    print("Timing method: median")
    print("Execution order: rotated")
    print("Throughput units: MiB/s")

    print("\nVERIFYING CORRECTNESS...")

    comparisons = verify_correctness(
        implementations
    )

    print(f"Correctness comparisons: {comparisons:,}")
    print("All correctness checks passed.")

    print("\nVERIFYING PAYLOAD HASHES...")

    hashes = verify_payloads(
        implementations
    )

    print(f"Payload hash comparisons: {hashes}")
    print(f"SHA-256: {EXPECTED_HASH}")
    print("All payload hashes match.")

    results: list[BenchmarkResult] = []

    for chunk_size in CHUNK_SIZES:
        print(
            f"\nCHUNK SIZE: {chunk_size // 1024} KiB"
        )

        chunk_results = benchmark_chunk(
            implementations,
            chunk_size,
        )

        results.extend(chunk_results)

        print_chunk_results(chunk_results)

    print_summary(results)

    elapsed = perf_counter() - start

    print(f"\nBenchmark time: {elapsed:.2f}s")
    print("CONTROLLED AVX2 XOR BENCHMARK COMPLETE")


if __name__ == "__main__":
    main()
