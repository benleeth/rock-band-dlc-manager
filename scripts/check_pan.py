"""Read only PAN prefixes and report short or unfamiliar payloads."""

import argparse
from collections import Counter
from pathlib import Path

from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.source_identity import SourceIdentityService


def inspect(path):
    inspector = PackageInspector()
    identity = SourceIdentityService()
    counts = Counter()
    with path.open("rb") as stream:
        before = identity.capture(stream)
        result = inspector.reader.read(stream)
        if not result.is_valid or not result.header:
            raise ValueError(result.validation.errors)
        for item in result.items:
            if not item.is_file or not item.name.lower().endswith(".pan"):
                continue
            size = item.data_size
            prefix = b""
            if size:
                prefix = inspector.payload_reader.read_prefix(
                    stream, result.header, item, min(size, 8)
                )
            status = inspector.signature_validator.validate(item, prefix)
            label = "empty" if not size else "recognized"
            if not status.is_valid:
                label = status.errors[0].code
            elif status.warnings:
                label = status.warnings[0].code
            counts[label] += 1
            if not status.is_valid or status.warnings or item.name.endswith("/immortalized.pan"):
                print(f"{item.name} | {size} bytes | {prefix.hex(' ') or 'empty'} | {label}")
        identity.verify(stream, before)
        identity.verify_path(path, before)
    print(f"{path.name} | {sum(counts.values())} PAN files | {dict(counts)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    inspect(parser.parse_args().source)
