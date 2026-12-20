"""Verify original license notices and removal of legacy code in built archives."""

import argparse
import tarfile
import zipfile
from collections.abc import Callable
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LICENSES = ("LICENSE", "src/rbmanager/vendor/pykg/LICENSE")
VENDOR = "rbmanager/vendor/pykg"
VENDOR_FILES = ("LICENSE", "README.md", "engine.py")
LEGACY = (
    "rbmanager/services/pkglens.py",
    "rbmanager/models/package.py",
    "tests/test_pkglens.py",
)


class DistributionError(ValueError):
    pass


def verify_contents(
    names: list[str],
    read: Callable[[str], bytes],
    *,
    wheel: bool,
    root: Path,
) -> None:
    """Validate archive members and exact license/attribution bytes."""
    if len(names) != len(set(names)):
        raise DistributionError("Duplicate archive members.")
    members = set(names)

    def require(name: str) -> bytes:
        if name not in members:
            raise DistributionError(f"Missing required file: {name}")
        return read(name)

    def compare(name: str, original: str) -> None:
        if require(name) != (root / original).read_bytes():
            raise DistributionError(f"Content differs from repository: {name}")

    if wheel:
        metadata = [name for name in names if name.endswith(".dist-info/METADATA")]
        if len(metadata) != 1:
            raise DistributionError("Expected exactly one wheel METADATA file.")
        metadata_path = metadata[0]
        metadata_dir = metadata_path.rsplit("/", 1)[0]
        for license_path in LICENSES:
            compare(f"{metadata_dir}/licenses/{license_path}", license_path)
        vendor_prefix = VENDOR
    else:
        roots = {name.split("/", 1)[0] for name in names}
        if len(roots) != 1:
            raise DistributionError("Expected one sdist root directory.")
        prefix = roots.pop()
        metadata_path = f"{prefix}/PKG-INFO"
        for license_path in LICENSES:
            compare(f"{prefix}/{license_path}", license_path)
        vendor_prefix = f"{prefix}/src/{VENDOR}"

    info = BytesParser().parsebytes(require(metadata_path))
    if info.get("License-Expression") != "MIT":
        raise DistributionError("Missing or unexpected License-Expression.")
    declared = set(info.get_all("License-File", []))
    if not set(LICENSES) <= declared:
        raise DistributionError("Distribution metadata omits an original License-File.")

    for filename in VENDOR_FILES:
        archive_path = f"{vendor_prefix}/{filename}"
        if filename == "engine.py":
            require(archive_path)
        else:
            compare(archive_path, f"src/{VENDOR}/{filename}")

    for name in names:
        if any(name == legacy or name.endswith(f"/{legacy}") for legacy in LEGACY):
            raise DistributionError(f"Legacy package integration included: {name}")


def verify_distribution(path: Path, *, root: Path = ROOT) -> None:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            names = [info.filename for info in archive.infolist() if not info.is_dir()]
            verify_contents(names, archive.read, wheel=True, root=root)
    elif path.name.endswith(".tar.gz"):
        with tarfile.open(path, "r:gz") as archive:
            names = [member.name for member in archive.getmembers() if member.isfile()]

            def read(name: str) -> bytes:
                stream = archive.extractfile(name)
                if stream is None:
                    raise DistributionError(f"Unreadable archive member: {name}")
                with stream:
                    return stream.read()

            verify_contents(names, read, wheel=False, root=root)
    else:
        raise DistributionError("Expected a .whl or .tar.gz distribution.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    args = parser.parse_args(argv)

    failed = False
    for path in args.archives:
        try:
            verify_distribution(path)
        except (DistributionError, OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
            print(f"FAIL: {path.name}: {exc}")
            failed = True
        else:
            print(f"PASS: {path.name}")
            print("  Project and original PyKG licenses present; exact contents verified.")
            print("  License metadata and vendored attribution present.")
            print("  Legacy integration absent.")

    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
