import struct

import pytest

from fixtures.packages import (
    build_named_package,
    build_package,
    replace_metadata_bytes,
)
from rbmanager.services.package_inspector import PackageInspector
from rbmanager.vendor.pykg import engine

@pytest.fixture
def inspector() -> PackageInspector:
    return PackageInspector()

def test_inspect_valid_package(inspector):
    result = inspector.inspect(
        build_named_package()
    )

    assert result.is_valid
    assert result.item_count == 4
    assert result.validation.error_count == 0
    assert result.validation.warning_count == 0


def test_inspect_valid_song_package(inspector):
    result = inspector.inspect(
        build_named_package(
            names=[
                b"USRDIR",
                b"ICON0.PNG",
                b"PARAM.SFO",
                b"PS3LOGO.DAT",
                b"USRDIR/TESTPACK/songs/songs.dta",
                b"USRDIR/TESTPACK/songs/afterlife/afterlife.mogg",
            ]
        )
    )

    assert result.is_valid
    assert result.item_count == 6

def test_inspect_invalid_header(inspector):
    result = inspector.inspect(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert result.items == ()
    assert result.item_count == 0

    assert "invalid_header" in {
        error.code
        for error in result.validation.errors
    }


def test_inspect_invalid_metadata(inspector):
    stream = replace_metadata_bytes(
        build_named_package(),
        4,
        struct.pack(">I", 0xFFFFFFFF),
    )

    result = inspector.inspect(stream)

    assert not result.is_valid
    assert result.items == ()

    assert "metadata_packet_out_of_bounds" in {
        error.code
        for error in result.validation.errors
    }


def test_inspect_invalid_filename(inspector):
    result = inspector.inspect(
        build_named_package(
            names=[b"USRDIR", b"\xff"]
        )
    )

    assert not result.is_valid
    assert result.items == ()

    assert "invalid_filename" in {
        error.code
        for error in result.validation.errors
    }

@pytest.mark.parametrize(
    ("name", "expected_code"),
    [
        (
            b"EBOOT.BIN",
            "executable",
        ),
        (
            b"malware.exe",
            "executable",
        ),
        (
            b"../ICON0.PNG",
            "unsafe_path",
        ),
        (
            b"/ICON0.PNG",
            "unsafe_path",
        ),
        (
            b"unexpected.txt",
            "unexpected_root_file",
        ),
        (
            b"USRDIR/CCF0099/license/rb1_export.txt.edat",
            "unexpected_location",
        ),
        (
            b"USRDIR/TESTPACK/songs/test/test.zip",
            "unsupported_extension",
        ),
    ],
)
def test_inspect_prohibited_content(
    inspector,
    name,
    expected_code,
):
    result = inspector.inspect(
        build_named_package(
            names=[b"USRDIR", b"ICON0.PNG", name]
        )
    )

    assert not result.is_valid
    assert result.items == ()
    assert result.item_count == 0

    assert expected_code in {
        error.code
        for error in result.validation.errors
    }

@pytest.mark.parametrize(
    "names",
    [
        [b"USRDIR", b"ICON0.PNG", b"ICON0.PNG"],
        [b"USRDIR", b"ICON0.PNG", b"icon0.png"],
    ],
)
def test_inspect_duplicate_paths(inspector, names):
    result = inspector.inspect(
        build_named_package(names=names)
    )

    assert not result.is_valid
    assert result.items == ()

    assert "duplicate_path" in {
        error.code
        for error in result.validation.errors
    }

@pytest.mark.parametrize(
    "name",
    [
        b"ICON0.PNG",
        b"EBOOT.BIN",
    ],
)
def test_inspect_preserves_metadata_warnings(
    inspector,
    name,
):
    metadata = (
        struct.pack(">III", 1, 4, 3)
        + struct.pack(">III", 2, 4, 5)
        + struct.pack(">III", 3, 4, 0xE)
        + struct.pack(">IIQ", 4, 8, 3664)
        + struct.pack(">IIHH", 5, 4, 0x1061, 0)
        + bytes(16)
    )

    stream = build_named_package(
        names=[b"USRDIR", name],
        metadata=metadata,
        header_size=144,
        data_offset=336,
        data_size=3664,
    )

    result = inspector.inspect(stream)

    assert result.validation.warning_count == 1

    assert result.validation.warnings[0].code == (
        "additional_metadata_bytes"
    )

    assert result.is_valid == (name == b"ICON0.PNG")

def test_invalid_structure_skips_content_validation(
    inspector,
    monkeypatch,
):
    def unexpected_validation(*args, **kwargs):
        pytest.fail(
            "Content validation must not run "
            "after structural rejection."
        )

    monkeypatch.setattr(
        inspector.validator,
        "validate_items",
        unexpected_validation,
    )

    result = inspector.inspect(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert result.items == ()

def test_inspector_decrypts_item_table_once(
    inspector,
    monkeypatch,
):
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

    result = inspector.inspect(stream)

    assert result.is_valid
    assert table_reads == 1
