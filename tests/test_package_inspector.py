import struct

import pytest

from fixtures.packages import (
    build_dlc_package,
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
        build_dlc_package()
    )

    assert result.is_valid
    assert result.item_count == 9
    assert result.validation.error_count == 0
    assert result.validation.warning_count == 0

def test_inspect_valid_song_package(inspector):
    result = inspector.inspect(
        build_dlc_package()
    )

    assert result.is_valid

    names = {item.name for item in result.items}

    assert "USRDIR/TESTPACK/songs/songs.dta" in names
    assert "USRDIR/TESTPACK/songs/test/test.mogg" in names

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
    "valid_components",
    [True, False],
)
def test_inspect_preserves_metadata_warnings(
    inspector,
    valid_components,
):
    metadata = (
        struct.pack(">III", 1, 4, 3)
        + struct.pack(">III", 2, 4, 5)
        + struct.pack(">III", 3, 4, 0xE)
        + struct.pack(">IIQ", 4, 8, 3664)
        + struct.pack(">IIHH", 5, 4, 0x1061, 0)
        + bytes(16)
    )

    entries = None

    if not valid_components:
        entries = [
            (b"USRDIR", b"", 0x80000004),
            (b"ICON0.PNG", b"icon", 0x80000003),
        ]

    stream = build_dlc_package(
        entries=entries,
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

    assert result.is_valid == valid_components

    if not valid_components:
        assert result.items == ()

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
    stream = build_dlc_package()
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

def test_inspect_missing_components(inspector):
    stream = build_dlc_package(
        entries=[
            (b"USRDIR", b"", 0x80000004),
            (b"ICON0.PNG", b"icon", 0x80000003),
        ]
    )

    result = inspector.inspect(stream)

    assert not result.is_valid
    assert result.items == ()
    assert result.item_count == 0

    codes = {
        error.code
        for error in result.validation.errors
    }

    assert "missing_root_file" in codes
    assert "missing_songs_dta" in codes


def test_inspect_empty_components(inspector):
    result = inspector.inspect(
        build_named_package()
    )

    assert not result.is_valid
    assert result.items == ()

    assert "empty_root_file" in {
        error.code
        for error in result.validation.errors
    }


def test_invalid_content_skips_component_validation(
    inspector,
    monkeypatch,
):
    def unexpected_validation(*args, **kwargs):
        pytest.fail(
            "Component validation must not run "
            "after content rejection."
        )

    monkeypatch.setattr(
        inspector.component_validator,
        "validate",
        unexpected_validation,
    )

    result = inspector.inspect(
        build_named_package(
            names=[b"USRDIR", b"EBOOT.BIN"]
        )
    )

    assert not result.is_valid
    assert result.items == ()

def test_invalid_structure_skips_component_validation(
    inspector,
    monkeypatch,
):
    def unexpected_validation(*args, **kwargs):
        pytest.fail(
            "Component validation must not run "
            "after structural rejection."
        )

    monkeypatch.setattr(
        inspector.component_validator,
        "validate",
        unexpected_validation,
    )

    result = inspector.inspect(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert result.items == ()
