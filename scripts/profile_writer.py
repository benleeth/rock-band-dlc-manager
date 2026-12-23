"""Profile only the writer inside the existing verified keep-all build benchmark."""

import cProfile
import pstats
from unittest.mock import patch

import profile_package_build

from rbmanager.vendor.pykg import engine


def main():
    profiler = cProfile.Profile()
    original = engine.repack_pkg
    calls = 0

    def measured(*args, **kwargs):
        nonlocal calls
        calls += 1
        return profiler.runcall(original, *args, **kwargs)

    with patch.object(engine, "repack_pkg", measured):
        profile_package_build.main()

    if calls != 1:
        raise RuntimeError(f"Expected one writer invocation, got {calls}")

    stats = pstats.Stats(profiler).strip_dirs()
    print("\nWRITER ONLY | exclusive times include profiling overhead")
    groups = {
        "Input reads": ("'read' of '_io.",),
        "Output writes": ("'write' of '_io.",),
        "Hash updates (all algorithms)": ("'update' of '_hashlib.",),
        "Verified input generator": ("chunks",),
        "Stream processing": ("crypt_stream", "debug_crypt"),
    }
    totals = dict.fromkeys(groups, 0.0)
    for (_, _, name), (_, _, seconds, _, _) in stats.stats.items():
        for label, patterns in groups.items():
            if any(p in name for p in patterns):
                totals[label] += seconds
                break
    totals["Other calls and overhead"] = stats.total_tt - sum(totals.values())
    for label, seconds in totals.items():
        print(f"{label:32} {seconds:9.4f}s  {seconds / stats.total_tt:7.2%}")

    print("\nTOP FUNCTIONS BY EXCLUSIVE TIME")
    stats.sort_stats("tottime").print_stats(20)
    print("\nINCLUSIVE TIMES | nested calls overlap")
    stats.sort_stats("cumulative").print_stats(15)


if __name__ == "__main__":
    main()
