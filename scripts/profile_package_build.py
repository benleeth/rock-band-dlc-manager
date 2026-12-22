"""Measure non-overlapping wall times for a keep-all build in a private workspace."""

import argparse
import shutil
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from benchmark_curation import fingerprint, memory

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.repack_inputs import RepackInputs
from rbmanager.services.repack_output import RepackOutput
from rbmanager.services.workspace_manager import WorkspaceManager


def profile(builder, prepared):
    durations = Counter()
    calls = Counter()

    def timed(label, fn):
        def wrapper(*args, **kwargs):
            start = perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                durations[label] += perf_counter() - start
                calls[label] += 1

        return wrapper

    publish = RepackOutput.publish

    def measured_publish(self, extraction, write, verify, **kwargs):
        return publish(
            self,
            extraction,
            timed("Writer", write),
            timed("Verification callback", verify),
            **kwargs,
        )

    with ExitStack() as stack:
        stack.enter_context(patch.object(RepackOutput, "publish", measured_publish))
        digest = timed("Output digest", RepackOutput._digest)
        stack.enter_context(patch.object(RepackOutput, "_digest", staticmethod(digest)))
        for owner, method, label in (
            (RepackInputs, "__init__", "Input validation and inventory"),
            (builder.inspector, "inspect", "Rebuilt inspection"),
            (RepackInputs, "revalidate", "Final revalidation"),
            (PrepackagingValidator, "_record", "Compare + fingerprint"),
            (CurationVerifier, "_verify_structure", "Curation structure"),
        ):
            stack.enter_context(patch.object(owner, method, timed(label, getattr(owner, method))))
        start = perf_counter()
        output = builder.build(prepared)
        total = perf_counter() - start

    for label in (
        "Input validation and inventory",
        "Writer",
        "Output digest",
        "Verification callback",
        "Rebuilt inspection",
        "Final revalidation",
    ):
        if calls[label] != 1:
            raise RuntimeError(f"Unexpected timing count for {label}: {calls[label]}")
    payload = (
        durations["Verification callback"]
        - durations["Rebuilt inspection"]
        - durations["Final revalidation"]
    )
    rows = {
        "Input validation and inventory": durations["Input validation and inventory"],
        "Writer": durations["Writer"],
        "Output digest": durations["Output digest"],
        "Rebuilt inspection": durations["Rebuilt inspection"],
        "Payload and manifest checks": payload,
        "Final revalidation": durations["Final revalidation"],
    }
    rows["Publication and other work"] = total - sum(rows.values())
    if min(rows.values()) < 0:
        raise RuntimeError("Overlapping phase measurements")
    size = output.stat().st_size
    print("\nBUILD WALL TIME")
    for label, seconds in rows.items():
        print(f"{label:32} {seconds:9.4f}s  {seconds / total:7.2%}")
    print(f"Total build: {total:.4f}s | {size / 1024**2 / total:.2f} MiB/s")
    print(f"Output: {size:,} bytes | writer: {size / 1024**2 / rows['Writer']:.2f} MiB/s")
    print("\nALREADY INCLUDED IN INPUT AND FINAL VALIDATION")
    for label in ("Compare + fingerprint", "Curation structure"):
        print(f"{label}: {durations[label]:.4f}s across {calls[label]:,} calls")
    print(f"Peak process RSS: {memory()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    args.workspace.mkdir(parents=True, exist_ok=True)
    required = 3 * source.stat().st_size + 512 * 1024**2
    if shutil.disk_usage(args.workspace).free < required:
        parser.error(f"Allow {required / 1024**3:.2f} GiB free in the workspace")
    print(f"Source: {source.name} | {source.stat().st_size:,} bytes")
    baseline = fingerprint(source)
    with tempfile.TemporaryDirectory(dir=args.workspace) as temp:
        manager = WorkspaceManager(Path(temp))
        extraction = PackageExtractor(manager).extract(source)
        try:
            curator = CurationVerifier(manager)
            songs = extraction.inspection.songs
            plan = curator.plan(extraction, [s.identifier for s in songs])
            curator.curate(extraction, plan)
            prepared = PrepackagingValidator(manager).prepare(extraction, plan)
            print(f"Profiling build only | {len(songs)} songs | {len(prepared.files)} files")
            profile(PackageBuilder(manager), prepared)
        finally:
            manager.cleanup(extraction.workspace)
        if any(manager.root.iterdir()):
            raise RuntimeError("Workspace cleanup failed")
    if fingerprint(source) != baseline:
        raise RuntimeError("Source hash changed")
    print("PASS validated build, source unchanged and cleanup verified")


if __name__ == "__main__":
    main()
