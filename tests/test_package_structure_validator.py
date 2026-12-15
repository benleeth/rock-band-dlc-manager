import struct
from io import BytesIO

import pytest

from rbmanager.services.package_structure_validator import (
    PackageStructureValidator,
)
from rbmanager.vendor.pykg import engine

@pytest.fixture
def validator() -> PackageStructureValidator:
    return PackageStructureValidator()


def build_package(
    metadata: bytes | None = None,
    **overrides,
) -> BytesIO:
    if metadata is None:
        metadata = (
            struct.pack(">III", 1, 4, 3)
            + struct.pack(">III", 2, 4, 5)
            + struct.pack(">III", 3, 4, 0xE)
            + struct.pack(">IIQ", 4, 8, 3680)
            + struct.pack(">IIHH", 5, 4, 0x1061, 0)
        )

    fields = {
        "magic": engine.PKG_MAGIC,
        "revision": 0x0000,
        "pkg_type": engine.PKG_TYPE_PS3,
        "meta_offset": 192,
        "meta_count": 5,
        "header_size": 128,
        "item_count": 4,
        "total_size": 4096,
        "data_offset": 320,
        "data_size": 3680,
        "content_id": b"UP0006-BLUS30050_00-TESTPACKAGE00000",
        "digest": bytes(16),
        "riv": bytes(16),
    }

    fields.update(overrides)

    header = struct.pack(
        engine.HDR_FMT,
        *fields.values(),
    )

    body = (
        header
        + bytes(engine.PKG_DIGEST_BLOCK)
        + metadata
        + bytes(engine.PKG_DIGEST_BLOCK)
    )

    return BytesIO(body + bytes(4096 - len(body)))

def test_valid_debug_header(validator):
    stream = build_package()

    result = validator.validate_header(stream)

    assert result.is_valid
    assert result.error_count == 0


def test_valid_retail_header(validator):
    stream = build_package(revision=0x8000)

    assert validator.validate_header(stream).is_valid

@pytest.mark.parametrize(
    ("overrides", "expected_code"),
    [
        (
            {"magic": b"FAKE"},
            "invalid_header",
        ),
        (
            {"pkg_type": 0xFFFF},
            "invalid_header",
        ),
        (
            {"revision": 0xFFFF},
            "unsupported_release_type",
        ),
        (
            {"total_size": 8192},
            "size_mismatch",
        ),
        (
            {"total_size": 2048},
            "size_mismatch",
        ),
        (
            {"item_count": 0},
            "invalid_item_count",
        ),
        (
            {"item_count": 100_001},
            "invalid_item_count",
        ),
        (
            {"item_count": 0xFFFFFFFF},
            "invalid_item_count",
        ),
        (
            {"meta_count": 0},
            "invalid_metadata_count",
        ),
        (
            {"meta_count": 257},
            "invalid_metadata_count",
        ),
        (
            {"meta_offset": 64},
            "invalid_metadata_offset",
        ),
        (
            {"meta_offset": 320},
            "invalid_metadata_offset",
        ),
        (
            {"meta_offset": 512},
            "invalid_metadata_offset",
        ),
        (
            {"data_offset": 8192},
            "invalid_data_offset",
        ),
        (
            {"data_offset": 2 * 1024**2},
            "metadata_too_large",
        ),
        (
            {"data_size": 0},
            "invalid_data_size",
        ),
        (
            {"data_size": 8192},
            "data_out_of_bounds",
        ),
        (
            {"data_size": 64},
            "item_table_out_of_bounds",
        ),
        (
            {"data_size": 0xFFFFFFFFFFFFFFFF},
            "data_out_of_bounds",
        ),
    ],
)
def test_malformed_header(
    validator,
    overrides,
    expected_code,
):
    stream = build_package(**overrides)

    result = validator.validate_header(stream)

    assert not result.is_valid
    assert expected_code in {
        error.code for error in result.errors
    }

@pytest.mark.parametrize("size", [0, 1, 4, 64, 127])
def test_truncated_header(validator, size):
    stream = BytesIO(bytes(size))

    result = validator.validate_header(stream)

    assert not result.is_valid
    assert result.errors[0].code == "truncated_header"

def test_package_size_limit(validator, monkeypatch):
    monkeypatch.setattr(
        validator,
        "MAX_PACKAGE_SIZE",
        2048,
    )

    stream = build_package()

    result = validator.validate_header(stream)

    assert not result.is_valid
    assert result.errors[0].code == "package_too_large"


def test_multiple_header_errors(validator):
    stream = build_package(
        item_count=0,
        meta_count=0,
        total_size=8192,
    )

    result = validator.validate_header(stream)

    assert not result.is_valid

    codes = {error.code for error in result.errors}

    assert {
        "invalid_item_count",
        "invalid_metadata_count",
        "size_mismatch",
    }.issubset(codes)

@pytest.mark.parametrize(
    ("overrides", "expected_code"),
    [
        (
            {"meta_offset": 160},
            "invalid_header_layout",
        ),
        (
            {"header_size": 64},
            "metadata_size_mismatch",
        ),
        (
            {"header_size": 32},
            "invalid_metadata_size",
        ),
        (
            {"data_size": 3776},
            "invalid_footer_size",
        ),
        (
            {"data_size": 3600},
            "invalid_footer_size",
        ),
    ],
)
def test_invalid_package_layout(
    validator,
    overrides,
    expected_code,
):
    result = validator.validate_header(
        build_package(**overrides)
    )

    assert not result.is_valid
    assert expected_code in {
        error.code for error in result.errors
    }

def test_valid_metadata(validator):
    result = validator.validate_metadata(build_package())

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


def test_valid_retail_metadata(validator):
    result = validator.validate_metadata(
        build_package(revision=0x8000)
    )

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


def test_metadata_rejects_invalid_header(validator):
    result = validator.validate_metadata(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert "invalid_header" in {
        error.code for error in result.errors
    }

def replace_metadata_bytes(
    stream: BytesIO,
    offset: int,
    data: bytes,
) -> BytesIO:
    stream.seek(192 + offset)
    stream.write(data)
    stream.seek(0)

    return stream
def test_duplicate_metadata_packet(validator):
    stream = replace_metadata_bytes(
        build_package(),
        12,
        struct.pack(">I", 1),
    )

    result = validator.validate_metadata(stream)

    assert not result.is_valid
    assert "duplicate_metadata_packet" in {
        error.code for error in result.errors
    }


def test_unknown_metadata_packet(validator):
    stream = replace_metadata_bytes(
        build_package(),
        0,
        struct.pack(">I", 0xFF),
    )

    result = validator.validate_metadata(stream)

    assert not result.is_valid
    assert "unsupported_metadata_packet" in {
        error.code for error in result.errors
    }


def test_invalid_metadata_packet_size(validator):
    stream = replace_metadata_bytes(
        build_package(),
        4,
        struct.pack(">I", 0),
    )

    result = validator.validate_metadata(stream)

    assert not result.is_valid
    assert "invalid_metadata_packet_size" in {
        error.code for error in result.errors
    }


def test_metadata_packet_out_of_bounds(validator):
    stream = replace_metadata_bytes(
        build_package(),
        4,
        struct.pack(">I", 0xFFFFFFFF),
    )

    result = validator.validate_metadata(stream)

    assert not result.is_valid
    assert "metadata_packet_out_of_bounds" in {
        error.code for error in result.errors
    }


def test_truncated_metadata_packet_header(validator):
    result = validator.validate_metadata(
        build_package(meta_count=6)
    )

    assert not result.is_valid
    assert "truncated_metadata_packet" in {
        error.code for error in result.errors
    }


def test_missing_required_metadata_packet(validator):
    result = validator.validate_metadata(
        build_package(meta_count=4)
    )

    assert not result.is_valid
    assert "missing_metadata_packet" in {
        error.code for error in result.errors
    }

def test_extended_metadata_with_padding(validator):
    metadata = (
        struct.pack(">III", 1, 4, 3)
        + struct.pack(">III", 2, 4, 5)
        + struct.pack(">III", 3, 4, 0xE)
        + struct.pack(">IIQ", 4, 8, 3584)
        + struct.pack(">IIHH", 5, 4, 0x1061, 0)
        + struct.pack(">II", 6, 12)
        + bytes(12)
        + struct.pack(">II", 7, 24)
        + bytes(24)
        + struct.pack(">II", 8, 8)
        + bytes(8)
        + struct.pack(">II", 9, 8)
        + bytes(8)
        + bytes(12)
    )

    stream = build_package(
        metadata=metadata,
        meta_count=9,
        header_size=224,
        data_offset=416,
        data_size=3584,
    )

    result = validator.validate_metadata(stream)

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 1

    assert result.warnings[0].code == (
        "additional_metadata_bytes"
    )

def build_item_package(
    records=None,
    **overrides,
) -> BytesIO:
    if records is None:
        records = [
            (128, 9, 0, 0, 0x80000004, 0),
            (144, 9, 192, 32, 0x80000003, 0),
            (160, 10, 224, 64, 0x80000003, 0),
            (176, 12, 288, 0, 0x80000003, 0),
        ]

    fields = {
        "item_count": len(records),
    }

    fields.update(overrides)

    stream = build_package(**fields)
    header = engine.read_header(stream)

    table = b"".join(
        struct.pack(engine.ITEM_FMT, *record)
        for record in records
    )

    encrypted_table = engine.crypt_stream(
        header,
        table,
        0,
    )

    stream.seek(header["data_offset"])
    stream.write(encrypted_table)
    stream.seek(0)

    return stream

def build_modified_item_package(
    index: int,
    field: int,
    value: int,
) -> BytesIO:
    records = [
        (128, 9, 0, 0, 0x80000004, 0),
        (144, 9, 192, 32, 0x80000003, 0),
        (160, 10, 224, 64, 0x80000003, 0),
        (176, 12, 288, 0, 0x80000003, 0),
    ]

    record = list(records[index])
    record[field] = value
    records[index] = tuple(record)

    return build_item_package(records)

def test_valid_debug_item_table(validator):
    result = validator.validate_item_table(
        build_item_package()
    )

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


def test_valid_retail_item_table(validator):
    result = validator.validate_item_table(
        build_item_package(revision=0x8000)
    )

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


def test_nonzero_directory_offset(validator):
    stream = build_modified_item_package(
        0, 2, 192
    )

    result = validator.validate_item_table(stream)

    assert result.is_valid


def test_empty_file_shared_offset(validator):
    stream = build_modified_item_package(
        3, 2, 224
    )

    result = validator.validate_item_table(stream)

    assert result.is_valid

@pytest.mark.parametrize(
    ("index", "field", "value", "expected_code"),
    [
        # Filename sizes.
        (1, 1, 0, "invalid_filename_size"),
        (1, 1, 1025, "invalid_filename_size"),
        (1, 1, 0xFFFFFFFF, "invalid_filename_size"),

        # Filename alignment and boundaries.
        (1, 0, 145, "unaligned_filename_offset"),
        (1, 0, 64, "filename_overlaps_table"),
        (1, 0, 3680, "filename_out_of_bounds"),
        (1, 0, 0xFFFFFFFF, "filename_out_of_bounds"),

        # Reserved fields.
        (1, 5, 1, "invalid_reserved_field"),
        (1, 5, 0xFFFFFFFF, "invalid_reserved_field"),

        # Directory records.
        (0, 3, 16, "directory_contains_data"),
        (0, 2, 4096, "directory_offset_out_of_bounds"),

        # File sizes.
        (1, 3, 512 * 1024**2 + 1, "file_too_large"),
        (1, 3, 0xFFFFFFFFFFFFFFFF, "file_too_large"),

        # File alignment and boundaries.
        (1, 2, 193, "unaligned_file_offset"),
        (1, 2, 64, "file_overlaps_table"),
        (1, 2, 3680, "file_out_of_bounds"),
        (1, 2, 0xFFFFFFFFFFFFFFFF, "file_out_of_bounds"),

        # Overlapping regions.
        (2, 0, 144, "overlapping_filename_ranges"),
        (2, 2, 208, "overlapping_file_ranges"),
        (1, 2, 160, "interleaved_item_regions"),
    ],
)
def test_invalid_item_record(
    validator,
    index,
    field,
    value,
    expected_code,
):
    stream = build_modified_item_package(
        index,
        field,
        value,
    )

    result = validator.validate_item_table(stream)

    assert not result.is_valid
    assert expected_code in {
        error.code for error in result.errors
    }

def test_total_filename_size_limit(
    validator,
    monkeypatch,
):
    monkeypatch.setattr(
        validator,
        "MAX_TOTAL_FILENAME_SIZE",
        32,
    )

    result = validator.validate_item_table(
        build_item_package()
    )

    assert not result.is_valid
    assert "filename_storage_limit_exceeded" in {
        error.code for error in result.errors
    }

def test_item_table_rejects_invalid_header(validator):
    result = validator.validate_item_table(
        build_package(magic=b"FAKE")
    )

    assert not result.is_valid
    assert "invalid_header" in {
        error.code for error in result.errors
    }


def test_item_table_rejects_invalid_metadata(
    validator,
):
    stream = replace_metadata_bytes(
        build_item_package(),
        4,
        struct.pack(">I", 0xFFFFFFFF),
    )

    result = validator.validate_item_table(stream)

    assert not result.is_valid
    assert "metadata_packet_out_of_bounds" in {
        error.code for error in result.errors
    }


def test_truncated_decrypted_item_table(
    validator,
    monkeypatch,
):
    stream = build_item_package()

    monkeypatch.setattr(
        engine,
        "decrypt_region",
        lambda *args: bytes(32),
    )

    result = validator.validate_item_table(stream)

    assert not result.is_valid
    assert "truncated_item_table" in {
        error.code for error in result.errors
    }
