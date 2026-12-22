"""Time the existing serial payload verification loop in a keep-all build."""

import hashlib
from collections import Counter
from contextlib import nullcontext
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import profile_package_build
from profile_package_build import profile as build_profile

from rbmanager.services import package_builder
from rbmanager.services.repack_inputs import RepackInputs
from rbmanager.vendor.pykg import engine


def profile(builder, prepared):
    elapsed = Counter()
    calls = Counter()
    sizes = Counter()
    scan = builder.inspector.inspect
    chunks = builder.reader.iter_chunks
    crypt = engine.crypt_stream
    revalidate = RepackInputs.revalidate
    start = stop = None

    def measure(label, function, *args, **kwargs):
        tick = perf_counter()
        value = function(*args, **kwargs)
        elapsed[label] += perf_counter() - tick
        calls[label] += 1
        return value

    def inspect(*args, **kwargs):
        nonlocal start
        result = scan(*args, **kwargs)
        start = perf_counter()
        return result

    def finish(inputs):
        nonlocal stop
        stop = perf_counter()
        return revalidate(inputs)

    class Stream:
        def __init__(self, stream):
            self.stream = stream

        def seek(self, *args):
            return measure("Seek", self.stream.seek, *args)

        def read(self, size):
            data = measure("Buffered read", self.stream.read, size)
            sizes["read"] += len(data)
            return data

    def timed_crypt(*args, **kwargs):
        if start is None or stop is not None:
            return crypt(*args, **kwargs)
        return measure("Payload processing", crypt, *args, **kwargs)

    class Digest:
        def __init__(self):
            self.inner = measure("SHA-256 setup", hashlib.sha256)

        def update(self, data):
            measure("SHA-256 update", self.inner.update, data)
            sizes["hashed"] += len(data)

        def digest(self):
            return measure("SHA-256 finish", self.inner.digest)

    def read_chunks(stream, header, item, **kwargs):
        sizes["files"] += 1
        for data in chunks(Stream(stream), header, item, **kwargs):
            sizes["chunks"] += 1
            yield data

    def serial_chunks(stream, header, item, *, chunk_size, **kwargs):
        return nullcontext(read_chunks(stream, header, item, chunk_size=chunk_size))

    print("SERIAL BASELINE ONLY | use profile_package_build.py for production timings")
    # Only replace the builder module's hashlib binding. Other modules keep the original.
    with (
        patch.object(builder.inspector, "inspect", inspect),
        patch.object(builder.reader, "iter_chunks", read_chunks),
        patch.object(builder.reader, "parallel_chunks", serial_chunks),
        patch.object(engine, "crypt_stream", timed_crypt),
        patch.object(package_builder, "hashlib", SimpleNamespace(sha256=Digest)),
        patch.object(RepackInputs, "revalidate", finish),
    ):
        build_profile(builder, prepared)

    if start is None or stop is None or stop <= start:
        raise RuntimeError("Verification boundaries were not observed")
    expected = sum(record.identity.size for record in prepared.files)
    if (
        sizes["hashed"] != expected
        or sizes["files"] != len(prepared.files)
        or calls["SHA-256 finish"] != len(prepared.files)
        or calls["SHA-256 update"] != sizes["chunks"]
        or not calls["Payload processing"]
    ):
        raise RuntimeError("Incomplete verification instrumentation")
    total = stop - start
    other = total - sum(elapsed.values())
    if other < 0:
        raise RuntimeError("Overlapping timers")
    print("\nPAYLOAD AND MANIFEST CHECKS (already included in build time)")
    for label, seconds in elapsed.items():
        print(f"{label:22} {seconds:9.5f}s {seconds / total:7.2%} {calls[label]:8,} calls")
    print(f"Other + timing overhead {other:9.5f}s {other / total:7.2%}")
    print(f"Verification: {total:.5f}s | {expected / 1024**2 / total:.2f} MiB/s")
    print(f"Files: {sizes['files']:,} | Chunks: {sizes['chunks']:,}")
    print(f"Buffered bytes read: {sizes['read']:,} | Payload bytes hashed: {expected:,}")


if __name__ == "__main__":
    with patch.object(profile_package_build, "profile", profile):
        profile_package_build.main()
