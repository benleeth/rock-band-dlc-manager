import argparse
import cProfile
import pstats
from pathlib import Path
from time import perf_counter

from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.workspace_manager import WorkspaceManager


def main():
    parser = argparse.ArgumentParser(
        description="Profile validated Rock Band PKG extraction.",
    )

    parser.add_argument(
        "source",
        type=Path,
        help="Source PKG file.",
    )

    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("workspace/profiling"),
        help="Temporary profiling workspace.",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("workspace/profiles/extraction.prof"),
        help="Profiler output file.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=30,
        help="Number of profiling entries to display.",
    )

    args = parser.parse_args()

    if not args.source.is_file():
        parser.error("Source must be an existing package file.")

    if args.limit < 1:
        parser.error("Limit must be greater than zero.")

    args.output.parent.mkdir(parents=True, exist_ok=True)

    manager = WorkspaceManager(args.workspace)
    extractor = PackageExtractor(manager)

    profiler = cProfile.Profile()

    print("ROCK BAND DLC EXTRACTION PROFILER")
    print(f"Source: {args.source.name}")
    print(f"Package size: {args.source.stat().st_size:,} bytes")
    print("\nPROFILING EXTRACTION...", flush=True)

    started = perf_counter()

    result = profiler.runcall(
        extractor.extract,
        args.source,
    )

    elapsed = perf_counter() - started

    try:
        throughput = result.bytes_written / 1024**2 / elapsed

        print("\nEXTRACTION RESULTS")
        print(f"Songs: {result.song_count}")
        print(f"Files: {result.files_written:,}")
        print(f"Directories: {result.directories_created:,}")
        print(f"Bytes written: {result.bytes_written:,}")
        print(f"Profiled extraction time: {elapsed:.3f}s")
        print(f"Profiled throughput: {throughput:.2f} MiB/s")

        profiler.dump_stats(str(args.output))

        print("\n" + "=" * 72)
        print("PROFILE: INTERNAL TIME")
        print("=" * 72)

        pstats.Stats(profiler).strip_dirs().sort_stats(pstats.SortKey.TIME).print_stats(args.limit)

        print("\n" + "=" * 72)
        print("PROFILE: CUMULATIVE TIME")
        print("=" * 72)

        pstats.Stats(profiler).strip_dirs().sort_stats(pstats.SortKey.CUMULATIVE).print_stats(
            args.limit
        )

        print(f"\nProfile saved: {args.output.resolve()}")

    finally:
        manager.cleanup(result.workspace)

        if result.workspace.root.exists():
            raise RuntimeError("Workspace cleanup failed.")

        print("Workspace cleanup verified.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
