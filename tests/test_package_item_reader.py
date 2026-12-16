import pytest

from rbmanager.models.package_item import PackageItem
from rbmanager.services.package_item_reader import PackageItemReader
from rbmanager.vendor.pykg import engine

from fixtures.packages import (
    build_named_package,
    build_package,
)

@pytest.fixture
def reader() -> PackageItemReader:
    return PackageItemReader()

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (b"ICON0.PNG", "ICON0.PNG"),
        (b"PARAM.SFO", "PARAM.SFO"),
        (b"PS3LOGO.DAT", "PS3LOGO.DAT"),
        (b"USRDIR", "USRDIR"),
        (
            b"USRDIR/TESTPACK/songs/songs.dta",
            "USRDIR/TESTPACK/songs/songs.dta",
        ),
        (
            "songs/café.mogg".encode("utf-8"),
            "songs/café.mogg",
        ),
        (
            "songs/日本語.mid".encode("utf-8"),
            "songs/日本語.mid",
        ),
    ],
)
def test_valid_filename(reader, raw, expected):
    assert reader.decode_filename(raw) == expected

@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"\x00",
        b"filename\x00",
        b"file\x00name",
        b"\xff",
        b"\xfe",
        b"\xc0\xaf",
        b"\xe2\x82",
        b"\xed\xa0\x80",
        b"file\nname",
        b"file\rname",
        b"file\tname",
        b"file\x1fname",
        b"file\x7fname",
        b"file\x1bname",
        "file\u0085name".encode("utf-8"),
        "file\ufffdname".encode("utf-8"),
        b"USRDIR\\songs\\file.mid",
    ],
)
def test_invalid_filename(reader, raw):
    with pytest.raises(ValueError):
        reader.decode_filename(raw)

@pytest.mark.parametrize(
    ("flags", "item_type", "is_directory", "is_file"),
    [
        (0x80000004, 0x04, True, False),
        (0x80000003, 0x03, False, True),
        (0x00000003, 0x03, False, True),
        (0x80000002, 0x02, False, True),
        (0x800000FF, 0xFF, False, False),
    ],
)
def test_package_item_properties(
    flags,
    item_type,
    is_directory,
    is_file,
):
    item = PackageItem(
        name="test",
        data_offset=128,
        data_size=0,
        flags=flags,
    )

    assert item.item_type == item_type
    assert item.is_directory == is_directory
    assert item.is_file == is_file

@pytest.mark.parametrize(
    "revision",
    [0x0000, 0x8000],
)
def test_read_valid_package(reader, revision):
    result = reader.read(
        build_named_package(revision=revision)
    )

    assert result.is_valid
    assert result.item_count == 4
    assert result.validation.error_count == 0
    assert result.validation.warning_count == 0

    assert [item.name for item in result.items] == [
        "USRDIR",
        "ICON0.PNG",
        "PARAM.SFO",
        "PS3LOGO.DAT",
    ]

    assert result.items[0].is_directory
    assert result.items[1].is_file
    assert result.items[2].is_file
    assert result.items[3].is_file

def test_read_unicode_filename(reader):
    result = reader.read(
        build_named_package(
            names=[
                b"USRDIR",
                "café.mid".encode("utf-8"),
            ]
        )
    )

    assert result.is_valid
    assert result.items[1].name == "café.mid"

@pytest.mark.parametrize(
    "invalid_name",
    [
        b"\xff",
        b"file\x00name",
        b"filename\x00",
        b"file\nname",
        b"file\\name",
        "file\ufffdname".encode("utf-8"),
    ],
)
def test_read_invalid_filename(reader, invalid_name):
    stream = build_named_package(
        names=[
            b"USRDIR",
            b"ICON0.PNG",
            invalid_name,
            b"PARAM.SFO",
        ]
    )

    result = reader.read(stream)

    assert not result.is_valid
    assert result.item_count == 0
    assert result.items == ()

    assert "invalid_filename" in {
        error.code
        for error in result.validation.errors
    }

def test_read_invalid_header(reader):
    result = reader.read(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert result.items == ()

    assert "invalid_header" in {
        error.code
        for error in result.validation.errors
    }


def test_read_invalid_item_table(reader):
    stream = build_named_package(
        names=[b"USRDIR", b""]
    )

    result = reader.read(stream)

    assert not result.is_valid
    assert result.items == ()

    assert "invalid_filename_size" in {
        error.code
        for error in result.validation.errors
    }


def test_read_truncated_filename(reader, monkeypatch):
    stream = build_named_package()
    original_decrypt = engine.decrypt_region

    def decrypt_region(stream, header, offset, size):
        if offset != 0:
            return b""

        return original_decrypt(
            stream,
            header,
            offset,
            size,
        )

    monkeypatch.setattr(
        engine,
        "decrypt_region",
        decrypt_region,
    )

    result = reader.read(stream)

    assert not result.is_valid
    assert result.items == ()

    assert "truncated_filename" in {
        error.code
        for error in result.validation.errors
    }

def test_item_table_decrypted_once(reader, monkeypatch):
    stream = build_named_package()
    original_decrypt = engine.decrypt_region

    table_reads = 0

    def decrypt_region(stream, header, offset, size):
        nonlocal table_reads

        if offset == 0:
            table_reads += 1

        return original_decrypt(
            stream,
            header,
            offset,
            size,
        )

    monkeypatch.setattr(
        engine,
        "decrypt_region",
        decrypt_region,
    )

    result = reader.read(stream)

    assert result.is_valid
    assert result.item_count == 4
    assert table_reads == 1

def test_validated_header_is_returned(reader):
    result = reader.read(
        build_named_package()
    )

    assert result.is_valid
    assert result.header is not None
    assert result.header["item_count"] == 4
    assert result.header["data_offset"] == 320
    assert result.header["data_size"] == 3680


def test_validated_header_is_read_only(reader):
    result = reader.read(
        build_named_package()
    )

    assert result.header is not None

    with pytest.raises(TypeError):
        result.header["data_offset"] = 0


def test_invalid_structure_exposes_no_header(reader):
    result = reader.read(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert result.header is None


def test_invalid_filename_exposes_no_header(reader):
    result = reader.read(
        build_named_package(
            names=[b"USRDIR", b"\xff"]
        )
    )

    assert not result.is_valid
    assert result.header is None


def test_invalid_item_table_exposes_no_header(reader):
    result = reader.read(
        build_named_package(
            names=[b"USRDIR", b""]
        )
    )

    assert not result.is_valid
    assert result.header is None
