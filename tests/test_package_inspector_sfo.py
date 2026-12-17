import pytest
from fixtures.packages import build_dlc_package
from fixtures.sfo import build_sfo

from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_payload_reader import PayloadReadError


@pytest.fixture
def inspector():
    return PackageInspector()


def test_inspector_returns_validated_sfo(inspector):
    result = inspector.inspect(build_dlc_package())

    assert result.is_valid
    assert result.sfo is not None
    assert result.sfo.title == "Rock Band"
    assert result.sfo.title_id == "BLUS30050"
    assert result.sfo.category == "GD"
    assert result.sfo.entry_count == 6


def test_inspector_rejects_invalid_sfo_structure(
    inspector,
    monkeypatch,
):
    original_read = inspector.payload_reader.read

    def read(stream, header, item, *, offset=0, size=None):
        if item.name == "PARAM.SFO" and size is None:
            return b"\x00PSF"

        return original_read(
            stream,
            header,
            item,
            offset=offset,
            size=size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read",
        read,
    )

    result = inspector.inspect(build_dlc_package())

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.validation.errors[0].code == "invalid_sfo_structure"


def test_inspector_rejects_unsupported_title_id(
    inspector,
    monkeypatch,
):
    original_read = inspector.payload_reader.read

    data = build_sfo(
        {
            "CATEGORY": "GD",
            "PARENTAL_LEVEL": 5,
            "PS3_SYSTEM_VER": "01.9200",
            "TITLE": "Unsupported Game",
            "TITLE_ID": "BLUS99999",
            "VERSION": "01.00",
        }
    )

    def read(stream, header, item, *, offset=0, size=None):
        if item.name == "PARAM.SFO" and size is None:
            return data

        return original_read(
            stream,
            header,
            item,
            offset=offset,
            size=size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read",
        read,
    )

    result = inspector.inspect(build_dlc_package())

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.validation.errors[0].code == "unsupported_title_id"


def test_inspector_rejects_sfo_read_failure(
    inspector,
    monkeypatch,
):
    original_read = inspector.payload_reader.read

    def read(stream, header, item, *, offset=0, size=None):
        if item.name == "PARAM.SFO" and size is None:
            raise PayloadReadError("Incomplete SFO payload.")

        return original_read(
            stream,
            header,
            item,
            offset=offset,
            size=size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read",
        read,
    )

    result = inspector.inspect(build_dlc_package())

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.validation.errors[0].code == "sfo_read_failed"


def test_inspector_bounds_metadata_reads(inspector, monkeypatch):
    original_read = inspector.payload_reader.read
    full_reads = []

    allowed_reads = {
        "PARAM.SFO": inspector.sfo_parser.MAX_FILE_SIZE,
        "USRDIR/TESTPACK/songs/songs.dta": 8 * 1024 * 1024,
    }

    def read(stream, header, item, *, offset=0, size=None):
        if size is None:
            full_reads.append(item.name)

            assert item.name in allowed_reads
            assert item.data_size <= allowed_reads[item.name]

        return original_read(
            stream,
            header,
            item,
            offset=offset,
            size=size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read",
        read,
    )

    result = inspector.inspect(build_dlc_package())

    assert result.is_valid

    assert full_reads == [
        "PARAM.SFO",
        "USRDIR/TESTPACK/songs/songs.dta",
    ]


def test_inspector_rejects_oversized_sfo(inspector, monkeypatch):
    monkeypatch.setattr(
        inspector.sfo_parser,
        "MAX_FILE_SIZE",
        4,
    )

    result = inspector.inspect(build_dlc_package())

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.validation.errors[0].code == "sfo_too_large"
