"""Measure steady-state threaded debug crypto throughput."""

import hashlib
import os
import platform
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from rbmanager.crypto import PythonCryptoBackend, get_backend
from rbmanager.vendor.pykg.engine import PKG_RELEASE_TYPE_DEBUG, crypt_stream

MIB = 1024 * 1024
PAYLOAD_SIZE = 32 * MIB
CHUNK_SIZE = 256 * 1024
REPEATS = 9
KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345
EXPECTED_SHA256 = "56a3bbaf2b365b4734f99241ff9b550b2d4040b9a5b72481e18b6fee4c23b50c"
HEADER = {"release_type": PKG_RELEASE_TYPE_DEBUG, "qa_digest": KEY}


def available_cpus() -> int:
    count = getattr(os, "process_cpu_count", os.cpu_count)
    return count() or 1


def peak_rss_mib() -> float | None:
    try:
        import resource
    except ImportError:
        return None

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if platform.system() == "Darwin":
        return rss / MIB
    if platform.system() == "Linux":
        return rss / 1024
    return None


def process(job: tuple[int, bytes]) -> bytes:
    offset, data = job
    return crypt_stream(HEADER, data, FIRST_BLOCK * 16 + offset)


def run_once(executor, jobs, output):
    cpu_start = time.process_time()
    start = time.perf_counter()
    for (offset, data), result in zip(jobs, executor.map(process, jobs), strict=True):
        output[offset : offset + len(data)] = result
    elapsed = time.perf_counter() - start
    cpu_elapsed = time.process_time() - cpu_start

    digest = hashlib.sha256(output).hexdigest()
    if digest != EXPECTED_SHA256:
        raise RuntimeError(f"Output hash mismatch: {digest}")
    return PAYLOAD_SIZE / MIB / elapsed, cpu_elapsed / elapsed


def main() -> None:
    native = get_backend()
    if not native.is_native:
        raise RuntimeError("Native acceleration is not active.")
    cpus = available_cpus()
    workers = sorted({1, 2, 4, 8, 16, cpus})
    payload = b"\xaa" * PAYLOAD_SIZE
    jobs = [
        (offset, payload[offset : offset + CHUNK_SIZE])
        for offset in range(0, PAYLOAD_SIZE, CHUNK_SIZE)
    ]
    output = bytearray(PAYLOAD_SIZE)
    backends = {"native": native, "python": PythonCryptoBackend()}
    results = {}
    verified = 0
    started = time.perf_counter()
    print("ROCK BAND DLC THREADED CRYPTO BENCHMARK")
    print(f"Architecture: {platform.machine()}")
    print(f"Python: {platform.python_version()}")
    print(f"Native backend: {native.name}")
    print(f"Available logical CPUs: {cpus}")
    print(f"Worker counts: {workers}")
    print(f"Payload: {PAYLOAD_SIZE // MIB} MiB; chunk: {CHUNK_SIZE // 1024} KiB")
    print(f"Repeats: {REPEATS}")
    for count in workers:
        for name, backend in backends.items():
            samples = []
            cpu_samples = []
            # Keep the selected backend fixed until every worker has finished.
            with patch(
                "rbmanager.vendor.pykg.engine.get_backend",
                new=lambda backend=backend: backend,
            ):
                with ThreadPoolExecutor(max_workers=count) as executor:
                    run_once(executor, jobs, output)
                    verified += 1
                    for repeat in range(REPEATS):
                        rate, cores = run_once(executor, jobs, output)
                        samples.append(rate)
                        cpu_samples.append(cores)
                        verified += 1
                        print(
                            f"{name:6} workers={count:3} repeat={repeat + 1}: "
                            f"{rate:8.2f} MiB/s; CPU equivalents={cores:.2f}"
                        )
            results[name, count] = (
                statistics.median(samples),
                statistics.median(cpu_samples),
                statistics.stdev(samples) / statistics.mean(samples) * 100,
            )
    print("\nSUMMARY (median throughput; CPU equivalents = CPU time / wall time)")
    print(
        f"{'Backend':>8} {'Workers':>7} {'MiB/s':>10} {'Speedup':>9} "
        f"{'Efficiency':>11} {'CPU eq.':>8} {'CV':>8}"
    )
    for name in backends:
        baseline = results[name, 1][0]
        for count in workers:
            rate, cores, cv = results[name, count]
            speedup = rate / baseline
            print(
                f"{name:>8} {count:7} {rate:10.2f} {speedup:8.2f}x "
                f"{speedup / count:10.2%} {cores:8.2f} {cv:7.2f}%"
            )
    rss = peak_rss_mib()
    print(f"\nProcess peak RSS: {rss:.2f} MiB" if rss is not None else "Peak RSS unavailable")
    print(f"Timed measurements: {len(workers) * len(backends) * REPEATS}")
    print(f"Output hashes verified: {verified}")
    print(f"Elapsed time: {time.perf_counter() - started:.2f}s")
    print("All output hashes matched.")


if __name__ == "__main__":
    main()
