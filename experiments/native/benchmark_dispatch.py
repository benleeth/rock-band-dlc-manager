import ctypes
import hashlib
import platform
import statistics
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD_DIR = ROOT / "native" / "build"

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345

MIB = 1024 * 1024
PAYLOAD_SIZE = 32 * MIB
REPEATS = 9

CHUNK_SIZES = (
    64 * 1024,
    256 * 1024,
    512 * 1024,
    1 * MIB,
    2 * MIB,
    4 * MIB,
    8 * MIB,
)

EXPECTED_HASH = (
    "56a3bbaf2b365b4734f99241ff9b550b2"
    "d4040b9a5b72481e18b6fee4c23b50c"
)

PAYLOAD = bytes([0xAA]) * PAYLOAD_SIZE


def configure_function(library, name):
    function = getattr(library, name)

    function.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]

    function.restype = ctypes.c_int

    return function


class Benchmark:
    def __init__(self, filename, backend):
        self.backend = backend
        self.library = ctypes.CDLL(
            str(BUILD_DIR / filename)
        )

        get_backend = self.library.rb_crypto_get_backend_name
        get_backend.argtypes = []
        get_backend.restype = ctypes.c_char_p

        selected = get_backend().decode("ascii")

        if selected != backend:
            raise RuntimeError(
                f"Expected {backend}, selected {selected}"
            )

        self.direct = configure_function(
            self.library,
            f"rb_{backend}_crypt",
        )

        self.dispatched = configure_function(
            self.library,
            "rb_debug_crypt",
        )

        self.input_buffer = ctypes.create_string_buffer(
            PAYLOAD,
            PAYLOAD_SIZE,
        )

        self.output_buffer = ctypes.create_string_buffer(
            PAYLOAD_SIZE
        )

        self.input_address = ctypes.addressof(
            self.input_buffer
        )

        self.output_address = ctypes.addressof(
            self.output_buffer
        )

    def process(self, function, chunk_size):
        for offset in range(
            0, PAYLOAD_SIZE, chunk_size
        ):
            size = min(
                chunk_size,
                PAYLOAD_SIZE - offset,
            )

            status = function(
                KEY,
                FIRST_BLOCK + offset // 16,
                self.input_address + offset,
                self.output_address + offset,
                size,
            )

            if status != 0:
                raise RuntimeError(
                    f"Native crypto failed: {status}"
                )

    def verify(self):
        digest = hashlib.sha256(
            self.output_buffer
        ).hexdigest()

        if digest != EXPECTED_HASH:
            raise RuntimeError(
                f"Unexpected output hash: {digest}"
            )

    def measure(self, function, chunk_size):
        started = time.perf_counter()

        self.process(function, chunk_size)

        elapsed = time.perf_counter() - started

        self.verify()

        return PAYLOAD_SIZE / MIB / elapsed


def coefficient_of_variation(samples):
    return (
        statistics.stdev(samples)
        / statistics.mean(samples)
        * 100
    )


def format_chunk(size):
    if size >= MIB:
        return f"{size // MIB} MiB"

    return f"{size // 1024} KiB"


def benchmark_backend(filename, backend):
    benchmark = Benchmark(filename, backend)

    print(f"\nBACKEND: {backend}")
    print(f"Library: {filename}\n")

    print(
        f"{'Chunk':>8} "
        f"{'Direct':>10} "
        f"{'Dispatch':>10} "
        f"{'Overhead':>10} "
        f"{'Direct CV':>10} "
        f"{'Disp. CV':>10}"
    )

    print("-" * 65)

    results = []

    for chunk_size in CHUNK_SIZES:
        functions = (
            ("direct", benchmark.direct),
            ("dispatch", benchmark.dispatched),
        )

        samples = {
            "direct": [],
            "dispatch": [],
        }

        # Warm up and validate both paths.
        for _, function in functions:
            benchmark.process(function, chunk_size)
            benchmark.verify()

        # Alternate execution order to reduce bias.
        for repeat in range(REPEATS):
            order = (
                functions
                if repeat % 2 == 0
                else functions[::-1]
            )

            for name, function in order:
                throughput = benchmark.measure(
                    function,
                    chunk_size,
                )

                samples[name].append(throughput)

        direct = statistics.median(samples["direct"])
        dispatch = statistics.median(samples["dispatch"])

        overhead = (direct / dispatch - 1) * 100

        direct_cv = coefficient_of_variation(
            samples["direct"]
        )

        dispatch_cv = coefficient_of_variation(
            samples["dispatch"]
        )

        print(
            f"{format_chunk(chunk_size):>8} "
            f"{direct:>10.2f} "
            f"{dispatch:>10.2f} "
            f"{overhead:>9.2f}% "
            f"{direct_cv:>9.2f}% "
            f"{dispatch_cv:>9.2f}%"
        )

        results.append(
            (chunk_size, direct, dispatch, overhead)
        )

    return results


def main():
    print("ROCK BAND DLC NATIVE DISPATCH BENCHMARK\n")
    print(f"Payload: {PAYLOAD_SIZE / MIB:.0f} MiB")
    print(f"Repeats: {REPEATS}")
    print(f"Chunk sizes: {len(CHUNK_SIZES)}")
    print("Throughput units: MiB/s")
    print(f"Expected SHA-256: {EXPECTED_HASH}")

    started = time.perf_counter()

    architecture = platform.machine().lower()

    if architecture in {"arm64", "aarch64"}:
        accelerated_backend = "arm64"
    elif architecture in {"x86_64", "amd64"}:
        accelerated_backend = "avx2"
    else:
        raise RuntimeError(
            f"Unsupported architecture: {architecture}"
        )

    print(f"Architecture: {architecture}")
    print(f"Accelerated backend: {accelerated_backend}")

    configurations = (
        ("librbcrypto_scalar.dylib", "scalar"),
        ("librbcrypto.dylib", accelerated_backend),
    )

    summaries = {}

    for filename, backend in configurations:
        summaries[backend] = benchmark_backend(
            filename,
            backend,
        )

    print("\nDEFAULT CHUNK SIZE: 256 KiB\n")

    for backend, results in summaries.items():
        _, direct, dispatch, overhead = next(
            result
            for result in results
            if result[0] == 256 * 1024
        )

        print(f"{backend.upper()}:")
        print(f"  Direct:   {direct:.2f} MiB/s")
        print(f"  Dispatch: {dispatch:.2f} MiB/s")
        print(f"  Overhead: {overhead:+.2f}%")

    measurements = (
        len(configurations)
        * len(CHUNK_SIZES)
        * REPEATS
        * 2
    )

    warmups = (
        len(configurations)
        * len(CHUNK_SIZES)
        * 2
    )

    elapsed = time.perf_counter() - started

    print("\nOVERALL RESULTS")
    print(f"Timed measurements: {measurements}")
    print(f"Output hashes verified: {measurements + warmups}")
    print(f"Elapsed time: {elapsed:.2f}s")
    print("All output hashes matched.")
    print("NATIVE DISPATCH BENCHMARK COMPLETE")


if __name__ == "__main__":
    main()
