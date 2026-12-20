import argparse
import tempfile
from pathlib import Path

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.workspace_manager import WorkspaceManager


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        manager = WorkspaceManager(Path(temp))
        service = CurationVerifier(manager)
        for indexes in ((0,), (1,), (0, 1)):
            extraction = PackageExtractor(manager).extract(args.source)
            try:
                songs = extraction.inspection.songs
                if len(songs) != 2:
                    raise ValueError("Expected a two-song package")
                plan = service.plan(extraction, [songs[i].identifier for i in indexes])
                result = service.curate(extraction, plan)
                titles = ", ".join(song.title for song in plan.retained_songs)
                print(f"[PASS] {titles} | warnings={result.warning_count}")
            finally:
                manager.cleanup(extraction.workspace)


if __name__ == "__main__":
    main()
