"""Measure writer hash updates by purpose during a verified keep-all build."""

import hashlib
from collections import Counter
from time import perf_counter_ns
from unittest.mock import patch

import profile_package_build

from rbmanager.services import repack_inputs
from rbmanager.vendor.pykg import engine

FIRST = "Input SHA-256 (QA pass)"
SECOND = "Input SHA-256 (write pass)"
QA = "QA SHA-1 (payload)"
META = "QA SHA-1 (header + table)"
BODY = "Output SHA-1 (package body)"


class TimedHash:
    def __init__(self, meter, digest, label):
        self.meter = meter
        self.digest = digest.digest
        self._update = digest.update
        self.label = label

    def update(self, data):
        meter = self.meter
        label = self.label
        if label == QA and meter.sizes[QA] == meter.payload:
            label = META
        start = perf_counter_ns()
        self._update(data)
        elapsed = perf_counter_ns() - start
        meter.times[label] += elapsed
        meter.calls[label] += 1
        meter.sizes[label] += len(data)


class HashMeter:
    def __init__(self, entries):
        self.payload = sum(e.size for e in entries if not e.is_directory)
        self.metadata = engine.HDR_SIZE + sum(
            engine.ITEM_RECORD_SIZE + engine.align16(len(e.name.encode())) for e in entries
        )
        self.times = Counter()
        self.calls = Counter()
        self.sizes = Counter()
        self.phase = None

    def sha1(self, *args, **kwargs):
        digest = hashlib.sha1(*args, **kwargs)
        if args:
            # One-shot header and metadata hashes have no update calls.
            return digest
        if self.phase is None and not kwargs:
            self.phase = FIRST
            return TimedHash(self, digest, QA)
        if self.phase == FIRST and kwargs == {"usedforsecurity": False}:
            self.phase = SECOND
            return TimedHash(self, digest, BODY)
        raise RuntimeError("Unexpected writer SHA-1 sequence")

    def sha256(self):
        if self.phase is None:
            raise RuntimeError("Input hashing outside a writer pass")
        return TimedHash(self, hashlib.sha256(), self.phase)

    def report(self, output_size, elapsed):
        expected = {
            FIRST: self.payload,
            QA: self.payload,
            META: self.metadata,
            SECOND: self.payload,
            BODY: output_size - 32,
        }
        print("\nWRITER HASH UPDATES ONLY")
        print(f"{'Purpose':30} {'Calls':>8} {'Bytes':>16} {'Seconds':>10} {'Writer':>8}")
        for label, size in expected.items():
            seconds = self.times[label] / 1e9
            print(
                f"{label:30} {self.calls[label]:8,} {self.sizes[label]:16,} "
                f"{seconds:10.6f} {seconds / elapsed:8.2%}"
            )
            if self.sizes[label] != size:
                raise RuntimeError(f"{label} expected {size:,} bytes, saw {self.sizes[label]:,}")
        total = sum(self.times.values()) / 1e9
        print(f"Total updates: {sum(self.calls.values()):,} | {total:.4f}s of {elapsed:.4f}s")
        print("PASS both input passes, QA metadata and output body byte counts")


def main():
    original = engine.repack_pkg
    reports = []

    def measured(src_dir, template_pkg, out_pkg, *args, **kwargs):
        meter = HashMeter(kwargs["verified_inputs"].entries)
        with (
            patch.object(engine, "hashlib", meter),
            patch.object(repack_inputs, "hashlib", meter),
        ):
            start = perf_counter_ns()
            result = original(src_dir, template_pkg, out_pkg, *args, **kwargs)
            elapsed = (perf_counter_ns() - start) / 1e9
        reports.append((meter, out_pkg.stat().st_size, elapsed))
        return result

    with patch.object(engine, "repack_pkg", measured):
        profile_package_build.main()
    if len(reports) != 1:
        raise RuntimeError(f"Expected one writer invocation, got {len(reports)}")
    meter, size, elapsed = reports[0]
    meter.report(size, elapsed)


if __name__ == "__main__":
    main()
