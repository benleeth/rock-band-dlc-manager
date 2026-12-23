import pytest

from rbmanager.models.package_item import PackageItem
from rbmanager.services.package_signature_validator import (
    PackageSignatureValidator,
)


@pytest.fixture
def validator() -> PackageSignatureValidator:
    return PackageSignatureValidator()


def make_item(
    name: str,
    size: int = 100,
    flags: int = 0x80000003,
) -> PackageItem:
    return PackageItem(
        name=name,
        data_offset=0,
        data_size=size,
        flags=flags,
    )


def error_codes(result) -> set[str]:
    return {error.code for error in result.errors}


@pytest.mark.parametrize(
    ("name", "prefix"),
    [
        ("ICON0.PNG", b"\x89PNG\r\n\x1a\n"),
        ("PS3LOGO.DAT", b"\x89PNG\r\n\x1a\n"),
        ("PARAM.SFO", b"\x00PSF"),
        ("test.mid.edat", b"NPD\x00"),
        ("test.milo_ps3", bytes.fromhex("AF DE BE CA")),
        ("test.milo_ps3", bytes.fromhex("AF DE BE CB")),
        ("test.milo_ps3", bytes.fromhex("AF DE BE CD")),
        ("test.mogg", bytes.fromhex("0B 00 00 00")),
        ("test.pan", bytes.fromhex("50 02 3C 00")),
        ("test.png_ps3", bytes.fromhex("01 04 08 00")),
        ("test.png_ps3", bytes.fromhex("01 08 18 00")),
        ("test.usr", b"USRI"),
        ("test.vnn", b"XNNI"),
        ("test.voc", b"FACE"),
        ("test.xvocab", b"VCBI"),
        ("test.mid", b"MThd"),
    ],
)
def test_valid_signature(validator, name, prefix):
    if name.startswith("test."):
        name = f"USRDIR/TESTPACK/songs/test/{name}"

    item = make_item(name)

    result = validator.validate(item, prefix)

    assert result.is_valid
    assert result.error_count == 0
    assert validator.required_prefix_size(item) == len(prefix)


@pytest.mark.parametrize(
    ("name", "prefix"),
    [
        ("ICON0.PNG", b"MZ\x00\x00\x00\x00\x00\x00"),
        ("PS3LOGO.DAT", b"\x7fELF\x00\x00\x00\x00"),
        ("PARAM.SFO", b"FAKE"),
        ("test.mogg", b"MZ\x00\x00"),
        ("test.mid.edat", b"MThd"),
        ("test.milo_ps3", bytes.fromhex("AF DE BE FF")),
        ("test.png_ps3", b"\x89PNG"),
        ("test.pan", b"FAKE"),
        ("test.usr", b"XNNI"),
        ("test.vnn", b"USRI"),
        ("test.voc", b"VCBI"),
        ("test.xvocab", b"FACE"),
        ("test.mid", b"NPD\x00"),
    ],
)
def test_invalid_signature(validator, name, prefix):
    if name.startswith("test."):
        name = f"USRDIR/TESTPACK/songs/test/{name}"

    result = validator.validate(
        make_item(name),
        prefix,
    )

    assert not result.is_valid
    assert "invalid_file_signature" in error_codes(result)
    assert result.errors[0].path == name


@pytest.mark.parametrize(
    ("name", "prefix"),
    [
        ("ICON0.PNG", b"\x89PNG"),
        ("PS3LOGO.DAT", b"\x89PNG\r\n"),
        ("PARAM.SFO", b"\x00PS"),
        ("USRDIR/TESTPACK/songs/test/test.mogg", b"\x0b"),
    ],
)
def test_truncated_signature(validator, name, prefix):
    result = validator.validate(
        make_item(name, size=100),
        prefix,
    )

    assert not result.is_valid
    assert "truncated_payload_prefix" in error_codes(result)


@pytest.mark.parametrize(
    ("name", "size"),
    [
        ("ICON0.PNG", 7),
        ("PS3LOGO.DAT", 7),
        ("PARAM.SFO", 3),
        ("USRDIR/TESTPACK/songs/test/test.mogg", 3),
    ],
)
def test_payload_too_small(validator, name, size):
    result = validator.validate(
        make_item(name, size=size),
        bytes(size),
    )

    assert not result.is_valid
    assert "payload_too_small" in error_codes(result)


def test_png_requires_complete_signature(validator):
    item = make_item("ICON0.PNG")

    result = validator.validate(
        item,
        b"\x89PNG\x00\x00\x00\x00",
    )

    assert not result.is_valid
    assert "invalid_file_signature" in error_codes(result)


@pytest.mark.parametrize(
    "extension",
    [".pan", ".mid_ok", ".mogg_ok", ".bin_ok"],
)
def test_permitted_empty_payload(validator, extension):
    item = make_item(
        f"USRDIR/TESTPACK/songs/test/test{extension}",
        size=0,
    )

    result = validator.validate(item, b"")

    assert result.is_valid
    assert validator.required_prefix_size(item) == 0


@pytest.mark.parametrize(
    "name",
    [
        "ICON0.PNG",
        "PARAM.SFO",
        "PS3LOGO.DAT",
        "USRDIR/TESTPACK/songs/test/test.mogg",
        "USRDIR/TESTPACK/songs/test/test.mid.edat",
        "USRDIR/TESTPACK/songs/songs.dta",
        "USRDIR/TESTPACK/songs/test/gen/test_weights.bin",
    ],
)
def test_unexpected_empty_payload(validator, name):
    item = make_item(name, size=0)

    result = validator.validate(item, b"")

    assert not result.is_valid
    assert "empty_payload" in error_codes(result)


@pytest.mark.parametrize(
    ("name", "prefix"),
    [
        (
            "USRDIR/TESTPACK/songs/test/gen/test_weights.bin",
            b"\x00" * 4,
        ),
        (
            "USRDIR/TESTPACK/songs/test/gen/test_weights.bin",
            b"\x1f" * 4,
        ),
        (
            "USRDIR/TESTPACK/songs/test/gen/test_weights.bin",
            b"\xf1" * 4,
        ),
        (
            "USRDIR/TESTPACK/songs/songs.dta",
            b"(\n  ",
        ),
    ],
)
def test_deferred_signature(validator, name, prefix):
    item = make_item(name)

    result = validator.validate(item, prefix)

    assert result.is_valid
    assert validator.required_prefix_size(item) == 0


def test_directory_requires_no_signature(validator):
    item = make_item(
        "USRDIR",
        size=0,
        flags=0x80000004,
    )

    result = validator.validate(item, b"")

    assert result.is_valid
    assert validator.required_prefix_size(item) == 0


def test_unsupported_signature_type(validator):
    item = make_item("USRDIR/TESTPACK/songs/test/test.unknown")

    result = validator.validate(item, b"FAKE")

    assert not result.is_valid
    assert "unsupported_signature_type" in error_codes(result)


@pytest.mark.parametrize(
    "extension",
    [".mid_ok", ".mogg_ok", ".bin_ok"],
)
def test_nonempty_marker_rejected(validator, extension):
    item = make_item(
        f"USRDIR/TESTPACK/songs/test/test{extension}",
        size=100,
    )

    result = validator.validate(item, b"FAKE")

    assert not result.is_valid
    assert "unsupported_signature_type" in error_codes(result)


def test_single_space_pan_warns(validator):
    item = make_item("USRDIR/pack/songs/song/song.pan", size=1)
    result = validator.validate(item, b" ")
    assert result.is_valid
    assert [(w.code, w.path) for w in result.warnings] == [("pan_space_placeholder", item.name)]


@pytest.mark.parametrize("payload", [b"\0", b"\t", b"\n", b"X", b"  ", b"   ", b"    "])
def test_other_short_pan_payloads_rejected(validator, payload):
    item = make_item("USRDIR/pack/songs/song/song.pan", size=len(payload))
    assert not validator.validate(item, payload).is_valid


@pytest.mark.parametrize(("name", "size"), [("song.mogg", 1), ("song.pan", 2), ("song.pan", 100)])
def test_pan_placeholder_requires_exact_size_and_extension(validator, name, size):
    item = make_item(f"USRDIR/pack/songs/song/{name}", size=size)
    assert not validator.validate(item, b" ").is_valid
