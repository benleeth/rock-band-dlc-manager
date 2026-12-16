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
from rbmanager.services.package_payload_reader import PayloadReadError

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

def test_inspector_returns_validated_header(inspector):
    result = inspector.inspect(
        build_dlc_package()
    )

    assert result.is_valid
    assert result.header is not None
    assert result.header["item_count"] == result.item_count
    assert result.header["data_offset"] == 320
    assert result.header["data_size"] == 3680


def test_inspector_header_is_read_only(inspector):
    result = inspector.inspect(
        build_dlc_package()
    )

    assert result.header is not None

    with pytest.raises(TypeError):
        result.header["data_size"] = 0


def test_inspector_preserves_header_identity(
    inspector,
    monkeypatch,
):
    stream = build_dlc_package()
    read_result = inspector.reader.read(stream)

    assert read_result.is_valid
    assert read_result.header is not None

    monkeypatch.setattr(
        inspector.reader,
        "read",
        lambda stream: read_result,
    )

    result = inspector.inspect(stream)

    assert result.is_valid
    assert result.header is read_result.header


def test_inspector_invalid_structure_exposes_no_header(
    inspector,
):
    result = inspector.inspect(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert result.header is None


def test_inspector_invalid_content_exposes_no_header(
    inspector,
):
    result = inspector.inspect(
        build_named_package(
            names=[b"USRDIR", b"EBOOT.BIN"]
        )
    )

    assert not result.is_valid
    assert result.header is None


def test_inspector_missing_components_exposes_no_header(
    inspector,
):
    result = inspector.inspect(
        build_dlc_package(
            entries=[
                (b"USRDIR", b"", 0x80000004),
                (b"ICON0.PNG", b"icon", 0x80000003),
            ]
        )
    )

    assert not result.is_valid
    assert result.header is None

@pytest.mark.parametrize(
    ("name", "payload"),
    [
        (b"ICON0.PNG", b"MZ" + bytes(6)),
        (b"PARAM.SFO", b"FAKE"),
        (b"PS3LOGO.DAT", b"NOTIMAGE"),
        (
            b"USRDIR/TESTPACK/songs/test/test.mogg",
            b"FAKE",
        ),
    ],
)
def test_inspector_rejects_invalid_signature(
    inspector,
    name,
    payload,
):
    entries = [
        (b"ICON0.PNG", b"\x89PNG\r\n\x1a\n", 0x80000003),
        (b"PARAM.SFO", b"\x00PSF", 0x80000003),
        (b"PS3LOGO.DAT", b"\x89PNG\r\n\x1a\n", 0x80000003),
        (b"USRDIR", b"", 0x80000004),
        (
            b"USRDIR/TESTPACK/songs/songs.dta",
            b"(test)",
            0x80000003,
        ),
        (
            b"USRDIR/TESTPACK/songs/test/test.mogg",
            b"\x0b\x00\x00\x00",
            0x80000003,
        ),
    ]

    entries = [
        (
            entry_name,
            payload if entry_name == name else data,
            flags,
        )
        for entry_name, data, flags in entries
    ]

    result = inspector.inspect(
        build_dlc_package(entries=entries)
    )

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None

    assert any(
        error.code == "invalid_file_signature"
        and error.path == name.decode()
        for error in result.validation.errors
    )

def test_inspector_rejects_payload_read_failure(
    inspector,
    monkeypatch,
):
    def failed_read(*args, **kwargs):
        raise PayloadReadError("Incomplete payload.")

    monkeypatch.setattr(
        inspector.payload_reader,
        "read_prefix",
        failed_read,
    )

    result = inspector.inspect(
        build_dlc_package()
    )

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None

    assert "payload_read_failed" in {
        error.code
        for error in result.validation.errors
    }

@pytest.mark.parametrize(
    "package_factory",
    [
        lambda: build_package(magic=b"FAKE"),
        lambda: build_named_package(
            names=[b"USRDIR", b"EBOOT.BIN"]
        ),
        lambda: build_named_package(),
    ],
)
def test_invalid_package_skips_signature_validation(
    inspector,
    monkeypatch,
    package_factory,
):
    def unexpected_read(*args, **kwargs):
        pytest.fail(
            "Rejected packages must not trigger payload reads."
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read_prefix",
        unexpected_read,
    )

    result = inspector.inspect(package_factory())

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None

def test_inspector_reads_only_required_prefixes(
    inspector,
    monkeypatch,
):
    original_read = inspector.payload_reader.read_prefix

    reads = {}

    def record_read(stream, header, item, size):
        reads[item.name] = size

        return original_read(
            stream,
            header,
            item,
            size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read_prefix",
        record_read,
    )

    result = inspector.inspect(
        build_dlc_package()
    )

    assert result.is_valid

    assert reads == {
        "ICON0.PNG": 8,
        "PARAM.SFO": 4,
        "PS3LOGO.DAT": 8,
        "USRDIR/TESTPACK/songs/test/test.mogg": 4,
    }

def test_signature_validation_reuses_validated_header(
    inspector,
    monkeypatch,
):
    stream = build_dlc_package()
    read_result = inspector.reader.read(stream)

    assert read_result.is_valid
    assert read_result.header is not None

    monkeypatch.setattr(
        inspector.reader,
        "read",
        lambda stream: read_result,
    )

    original_read = inspector.payload_reader.read_prefix

    def verify_header(stream, header, item, size):
        assert header is read_result.header

        return original_read(
            stream,
            header,
            item,
            size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read_prefix",
        verify_header,
    )

    result = inspector.inspect(stream)

    assert result.is_valid
    assert result.header is read_result.header
