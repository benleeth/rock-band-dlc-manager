"""Read only the relevant file prefixes in five packages from the expanded inventory."""

import argparse
from pathlib import Path, PurePosixPath

from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_signature_validator import PackageSignatureValidator
from rbmanager.services.source_identity import SourceIdentityService

TARGETS = {
    **{f"RB4-to-RB2-DLC-{n}.pkg": ".milo_ps3.bak" for n in (1, 2, 3)},
    "The-Beatles-Rock-Band-DLC.pkg": "_keep.png",
    "LaneBreakers2025_1x.pkg": "/ifightdragonsmove.mogg",
}


def describe(name, files, read):
    item = files.get(name)
    if item is None:
        print(f"  MISSING {name}")
        return
    prefix = read(item, min(8, item.data_size)) if item.data_size else b""
    validator = PackageSignatureValidator
    if name.endswith(".png"):
        signatures = (validator.PNG_SIGNATURE,)
    else:
        extension = PurePosixPath(name.removesuffix(".bak")).suffix
        signatures = validator.EXTENSION_SIGNATURES[extension]
    match = any(prefix.startswith(sig) for sig in signatures)
    print(f"  {name} | {item.data_size:,} bytes | {prefix.hex(' ') or 'empty'} | known={match}")


def inspect(path):
    inspector = PackageInspector()
    identity = SourceIdentityService()
    with path.open("rb") as stream:
        before = identity.capture(stream)
        result = inspector.reader.read(stream)
        if not result.is_valid or not result.header:
            raise ValueError("Structural inspection failed")
        issues = inspector.validator.validate_items(result.items).errors
        if any(issue.code != "unsupported_extension" for issue in issues):
            raise ValueError("Unexpected content policy failure")
        files = {i.name: i for i in result.items if i.is_file}

        def read(item, size):
            return inspector.payload_reader.read_prefix(stream, result.header, item, size)

        matches = sorted(n for n in files if n.endswith(TARGETS[path.name]))
        if not matches:
            raise ValueError("No matching diagnostic items")
        for name in matches:
            describe(name, files, read)
            if name.endswith(".bak"):
                describe(name.removesuffix(".bak"), files, read)
            elif name.endswith(".png"):
                describe(name + "_ps3", files, read)
        identity.verify(stream, before)
        identity.verify_path(path, before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root
    if not root.is_dir():
        parser.error("Choose the catalog folder")
    seen = set()
    failed = False
    for path in sorted(root.rglob("*")):
        if path.name not in TARGETS or path.is_symlink() or not path.is_file():
            continue
        seen.add(path.name)
        print(path.relative_to(root))
        try:
            inspect(path)
        except Exception as exc:
            print(f"  ERROR {exc}")
            failed = True
    for name in sorted(TARGETS.keys() - seen):
        print(f"Package not found: {name}")
    return int(failed or seen != TARGETS.keys())


if __name__ == "__main__":
    raise SystemExit(main())
