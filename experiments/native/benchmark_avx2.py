
import ctypes
import hashlib
import statistics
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

BASELINE = "Original AVX2"
REPEATS = 7

LIBRARIES = {
    "Original AVX2":
        "libdebug_keystream_avx2.dylib",
    "Precomputed":
        "libdebug_keystream_avx2_precomputed.dylib",
    "Transposed":
        "libdebug_keystream_avx2_transpose.dylib",
    "Vectorized counters":
        "libdebug_keystream_avx2_counters.dylib",
    "Five-round unrolling":
        "libdebug_keystream_avx2_unrolled.dylib",
    "Full unrolling":
        "libdebug_keystream_avx2_unrolled_full.dylib",
    "Rolling schedule":
        "libdebug_keystream_avx2_rolling.dylib",
}


class NativeBackend:
    def __init__(self, name: str, filename: str):
        self.name = name
        self.path = NATIVE_DIR / filename

        if not self.path.is_file():
            raise FileNotFoundError(self.path)

        self.library = ctypes.CDLL(str(self.path))
        self.function = self.library.rb_debug_keystream

        self.function.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint64,
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]

        self.function.restype = ctypes.c_int

    def keystream(
        self,
        key: bytes,
        first_block: int,
        size: int,
    ) -> bytes:
        if len(key) != 16:
            raise ValueError("Key must contain 16 bytes.")

        if not 0 <= first_block <= MAX_COUNTER:
            raise ValueError("Counter is out of range.")

        if size < 0:
            raise ValueError("Size cannot be negative.")

        if size == 0:
            return b""

        block_count = (size + 15) // 16

        if block_count - 1 > MAX_COUNTER - first_block:
            raise OverflowError("Counter would overflow.")

        key_buffer = ctypes.create_string_buffer(
            key,
            len(key),
        )

        output = ctypes.create_string_buffer(size)

        status = self.function(
            key_buffer,
            first_block,
            output,
            size,
        )

        if status != 0:
            raise RuntimeError(
                f"{self.name}: native error {status}"
            )

        return output.raw

    def crypt(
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


def load_backends() -> list[NativeBackend]:
    return [
        NativeBackend(name, filename)
        for name, filename in LIBRARIES.items()
    ]


def verify_correctness(
    backends: list[NativeBackend],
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

    for key in keys:
        for counter in counters:
            for size in sizes:
                expected = debug_keystream(
                    key,
                    counter,
                    size,
                )

                for backend in backends:
                    actual = backend.keystream(
                        key,
                        counter,
                        size,
                    )

                    if actual != expected:
                        raise AssertionError(
                            f"{backend.name}: "
                            f"key={key.hex()}, "
                            f"counter={counter}, "
                            f"size={size}"
                        )

                    comparisons += 1

    for backend in backends:
        expected = debug_keystream(
            KEY,
            MAX_COUNTER,
            16,
        )

        actual = backend.keystream(
            KEY,
            MAX_COUNTER,
            16,
        )

        if actual != expected:
            raise AssertionError(
                f"{backend.name}: maximum counter mismatch"
            )

        comparisons += 1

        try:
            backend.keystream(
                KEY,
                MAX_COUNTER,
                17,
            )
        except OverflowError:
            comparisons += 1
        else:
            raise AssertionError(
                f"{backend.name}: overflow not rejected"
            )

    return comparisons


def process_payload(
    backend: NativeBackend,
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

        encrypted = backend.crypt(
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
    backends: list[NativeBackend],
) -> int:
    comparisons = 0

    for backend in backends:
        for chunk_size in CHUNK_SIZES:
            actual = process_payload(
                backend,
                chunk_size,
                verify=True,
            )

            if actual != EXPECTED_HASH:
                raise AssertionError(
                    f"{backend.name}: payload hash mismatch "
                    f"at chunk size {chunk_size}"
                )

            comparisons += 1

        print(f"  {backend.name}: passed")

    return comparisons


def benchmark_chunk(
    backends: list[NativeBackend],
    chunk_size: int,
) -> list[BenchmarkResult]:
    samples: dict[str, list[float]] = {
        backend.name: []
        for backend in backends
    }

    # Warm up each implementation before timing.
    for backend in backends:
        process_payload(
            backend,
            chunk_size,
        )

    # Rotate execution order so each backend occupies
    # every position exactly once.
    for repeat in range(REPEATS):
        start_index = repeat % len(backends)

        order = (
            backends[start_index:]
            + backends[:start_index]
        )

        for backend in order:
            start = perf_counter()

            process_payload(
                backend,
                chunk_size,
            )

            elapsed = perf_counter() - start

            throughput = (
                PAYLOAD_SIZE / (1024 * 1024)
            ) / elapsed

            samples[backend.name].append(throughput)

    return [
        BenchmarkResult(
            name=backend.name,
            chunk_size=chunk_size,
            samples=tuple(samples[backend.name]),
        )
        for backend in backends
    ]


def print_chunk_results(
    results: list[BenchmarkResult],
) -> None:
    baseline = next(
        result.median
        for result in results
        if result.name == BASELINE
    )

    print(
        f"{'Implementation':<24}"
        f"{'Median':>10}"
        f"{'Min':>10}"
        f"{'Max':>10}"
        f"{'CV %':>9}"
        f"{'Speedup':>10}"
    )

    print("-" * 73)

    for result in sorted(
        results,
        key=lambda item: item.median,
        reverse=True,
    ):
        print(
            f"{result.name:<24}"
            f"{result.median:>10.2f}"
            f"{result.minimum:>10.2f}"
            f"{result.maximum:>10.2f}"
            f"{result.variation:>9.2f}"
            f"{result.median / baseline:>9.2f}x"
        )


def print_summary(
    results: list[BenchmarkResult],
) -> None:
    defaults = sorted(
        (
            result
            for result in results
            if result.chunk_size == DEFAULT_CHUNK_SIZE
        ),
        key=lambda item: item.median,
        reverse=True,
    )

    winner = defaults[0]

    baseline = next(
        result
        for result in defaults
        if result.name == BASELINE
    )

    fastest = max(
        results,
        key=lambda item: item.median,
    )

    print("\nDEFAULT CHUNK RANKING")
    print_chunk_results(defaults)

    print("\nOVERALL RESULTS")
    print(f"Winner: {winner.name}")
    print(f"Default throughput: {winner.median:.2f} MiB/s")
    print(f"Default variation: {winner.variation:.2f}%")

    print(
        "Improvement over original AVX2: "
        f"{(winner.median / baseline.median - 1) * 100:.2f}%"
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
        f"250 MiB/s target: "
        f"{winner.median / 250 * 100:.2f}%"
    )

    print(
        f"500 MiB/s stretch target: "
        f"{winner.median / 500 * 100:.2f}%"
    )


def main() -> None:
    start = perf_counter()

    backends = load_backends()

    if REPEATS != len(backends):
        raise ValueError(
            "Repetitions must equal backend count "
            "for balanced execution-order rotation."
        )

    print("ROCK BAND DLC CONTROLLED AVX2 BENCHMARK")
    print(f"Implementations: {len(backends)}")
    print(f"Payload: {PAYLOAD_SIZE // (1024 * 1024)} MiB")
    print(f"Chunk configurations: {len(CHUNK_SIZES)}")
    print(f"Repeats: {REPEATS}")
    print("Timing method: median")
    print("Execution order: rotated")
    print("Throughput units: MiB/s")

    print("\nVERIFYING CORRECTNESS...")

    comparisons = verify_correctness(backends)

    print(f"Correctness comparisons: {comparisons:,}")
    print("All correctness checks passed.")

    print("\nVERIFYING PAYLOAD HASHES...")

    hashes = verify_payloads(backends)

    print(f"Payload hash comparisons: {hashes}")
    print(f"SHA-256: {EXPECTED_HASH}")
    print("All payload hashes match.")

    results: list[BenchmarkResult] = []

    for chunk_size in CHUNK_SIZES:
        print(f"\nCHUNK SIZE: {chunk_size // 1024} KiB")

        chunk_results = benchmark_chunk(
            backends,
            chunk_size,
        )

        results.extend(chunk_results)

        print_chunk_results(chunk_results)

    print_summary(results)

    elapsed = perf_counter() - start

    print(f"\nBenchmark time: {elapsed:.2f}s")
    print("CONTROLLED AVX2 BENCHMARK COMPLETE")


if __name__ == "__main__":
    main()
