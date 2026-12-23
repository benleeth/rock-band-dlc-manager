from io import BytesIO
from unittest.mock import patch

import pytest
from fixtures.packages import build_dlc_package
from test_package_builder import two_songs

from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.selection_store import selection_key

HEADER = bytes.fromhex("0d000000540d0000")


def variant(header=HEADER, *, orphan=False, truncated=False):
    def build(entries):
        audio = header if truncated else header + bytes(3500)
        path = b"USRDIR/TESTPACK/songs/one/one.mogg"
        if orphan:
            entries.append((path[:-5] + b"extra.mogg", audio, 0x80000003))
        else:
            entries = [(p, audio if p == path else data, flags) for p, data, flags in entries]
        stream = build_dlc_package(entries, total_size=8192, data_size=7776)
        stream.seek(8191)
        stream.write(b"\0")
        stream.seek(0)
        return stream

    with patch("test_package_builder.build_dlc_package", build):
        return two_songs()


def test_variant_is_scoped_to_declared_audio():
    inspector = PackageInspector()
    info = inspector.inspect(BytesIO(variant()))
    assert info.is_valid, info.validation.errors
    assert set(info.song_warnings) == {"one_v2"}
    assert selection_key(info) != selection_key(inspector.inspect(BytesIO(two_songs())))
    assert "0x0D" in info.song_warnings["one_v2"]


@pytest.mark.parametrize(
    "options",
    [
        {"header": b"INVALID!"},
        {"header": HEADER[:4] + bytes(4)},
        {"orphan": True},
        {"truncated": True},
    ],
)
def test_unrecognized_audio_still_rejected(options):
    info = PackageInspector().inspect(BytesIO(variant(**options)))
    assert "invalid_file_signature" in {e.code for e in info.validation.errors}
