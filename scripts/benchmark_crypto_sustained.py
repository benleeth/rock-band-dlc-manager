"""Benchmark bounded, sustained native debug cryptography."""

import hashlib
import os
import platform
import statistics
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from rbmanager.crypto import get_backend
from rbmanager.vendor.pykg.engine import PKG_RELEASE_TYPE_DEBUG, crypt_stream

MIB = 1024 * 1024
PAYLOAD_SIZE = 1024 * MIB
CHUNK_SIZES = (64 * 1024, 256 * 1024, 512 * 1024, MIB)
REPEATS = 3
KEY = bytes.fromhex("00112233445566778899aabbccddeeff")
FIRST_BLOCK = 12345
HEADER = {"release_type": PKG_RELEASE_TYPE_DEBUG, "qa_digest": KEY}


def available_cpus() -> int:
    return getattr(os, "process_cpu_count", os.cpu_count)() or 1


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


def process(offset: int, data: bytes) -> bytes:
    return crypt_stream(HEADER, data, FIRST_BLOCK * 16 + offset)


def reference_digest() -> str:
    # Independent execution path: optimized Python backend, sequential.
    from rbmanager.crypto import PythonCryptoBackend

    backend = PythonCryptoBackend()
    data = b"\xaa" * MIB
    digest = hashlib.sha256()
    for offset in range(0, PAYLOAD_SIZE, MIB):
        digest.update(backend.debug_crypt(KEY, FIRST_BLOCK + offset // 16, data))
    return digest.hexdigest()


def run_once(executor, workers, chunk_size, expected):
    data = b"\xaa" * chunk_size
    offsets = iter(range(0, PAYLOAD_SIZE, chunk_size))
    pending = deque()
    limit = 2 * workers
    digest = hashlib.sha256()
    processed = 0
    peak_pending = 0
    cpu_start = time.process_time()
    start = time.perf_counter()
    for _ in range(limit):
        offset = next(offsets, None)
        if offset is None:
            break
        pending.append(executor.submit(process, offset, data))
    peak_pending = len(pending)
    while pending:
        result = pending.popleft().result()
        if len(result) != chunk_size:
            raise RuntimeError("Unexpected output length")
        digest.update(result)
        processed += len(result)
        del result
        offset = next(offsets, None)
        if offset is not None:
            pending.append(executor.submit(process, offset, data))
        peak_pending = max(peak_pending, len(pending))
    elapsed = time.perf_counter() - start
    cpu_elapsed = time.process_time() - cpu_start
    if processed != PAYLOAD_SIZE or digest.hexdigest() != expected:
        raise RuntimeError("Output verification failed")
    return processed / MIB / elapsed, cpu_elapsed / elapsed, peak_pending, elapsed


def main() -> None:
    backend = get_backend()
    if not backend.is_native:
        raise RuntimeError("Native acceleration is not active")
    cpus = available_cpus()
    workers = sorted({n for n in (1, 2, 4, 6, 8, 9, cpus) if n <= cpus})
    print("ROCK BAND DLC SUSTAINED CRYPTO BENCHMARK")
    print(f"Architecture: {platform.machine()}; Python: {platform.python_version()}")
    print(f"Backend: {backend.name}; available CPUs: {cpus}; workers: {workers}")
    print(f"Payload: {PAYLOAD_SIZE // MIB} MiB; repeats: {REPEATS}")
    print("Timing includes ordered output hashing and bounded scheduling.")
    started = time.perf_counter()
    print("Generating sequential Python reference hash...")
    expected = reference_digest()
    print(f"Reference SHA-256: {expected}")
    results = {}
    verified = 0
    for chunk in CHUNK_SIZES:
        for count in workers:
            samples = []
            cores = []
            with ThreadPoolExecutor(max_workers=count) as executor:
                # Full verified warmup for each configuration.
                run_once(executor, count, chunk, expected)
                verified += 1
                for repeat in range(REPEATS):
                    rate, cpu, pending, elapsed = run_once(executor, count, chunk, expected)
                    samples.append(rate)
                    cores.append(cpu)
                    verified += 1
                    print(
                        f"chunk={chunk // 1024:4} KiB workers={count:2} "
                        f"repeat={repeat + 1}: {rate:8.2f} MiB/s; "
                        f"CPU eq={cpu:.2f}; pending={pending}; elapsed={elapsed:.3f}s"
                    )
            results[chunk, count] = (
                statistics.median(samples),
                statistics.median(cores),
                statistics.stdev(samples) / statistics.mean(samples) * 100,
            )
    print("\nSUMMARY (median throughput)")
    print("Chunk KiB  Workers      MiB/s   Speedup  Efficiency   CPU eq       CV")
    for (chunk, count), (rate, cpu, cv) in results.items():
        speedup = rate / results[chunk, 1][0]
        print(
            f"{chunk // 1024:9} {count:8} {rate:10.2f} {speedup:8.2f}x "
            f"{speedup / count:10.2%} {cpu:8.2f} {cv:7.2f}%"
        )
    rss = peak_rss_mib()
    print(f"Peak RSS: {rss:.2f} MiB" if rss is not None else "Peak RSS unavailable")
    print(f"Timed measurements: {len(results) * REPEATS}")
    print(f"Output hashes verified: {verified}")
    print(f"Elapsed time: {time.perf_counter() - started:.2f}s")
    print("All output hashes matched.")


if __name__ == "__main__":
    main()
