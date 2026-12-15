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


def build_package(**overrides) -> BytesIO:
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

    return BytesIO(header + bytes(4096 - len(header)))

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
