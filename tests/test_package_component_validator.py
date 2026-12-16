import pytest

from rbmanager.models.package_item import PackageItem
from rbmanager.services.package_component_validator import (
    PackageComponentValidator,
)

@pytest.fixture
def validator() -> PackageComponentValidator:
    return PackageComponentValidator()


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


@pytest.fixture
def valid_items() -> list[PackageItem]:
    return [
        make_item("ICON0.PNG"),
        make_item("PARAM.SFO"),
        make_item("PS3LOGO.DAT"),
        make_item("USRDIR", 0, 0x80000004),
        make_item("USRDIR/TESTPACK/songs/songs.dta"),
        make_item("USRDIR/TESTPACK/songs/test/test.mogg"),
    ]


def error_codes(result) -> set[str]:
    return {error.code for error in result.errors}

def test_valid_components(validator, valid_items):
    result = validator.validate(valid_items)

    assert result.is_valid
    assert result.error_count == 0


def test_accepts_iterable(validator, valid_items):
    result = validator.validate(iter(valid_items))

    assert result.is_valid


def test_empty_package(validator):
    result = validator.validate([])

    assert not result.is_valid
    assert result.error_count == 5

@pytest.mark.parametrize(
    "name",
    ["ICON0.PNG", "PARAM.SFO", "PS3LOGO.DAT"],
)
def test_missing_root_file(validator, valid_items, name):
    items = [
        item for item in valid_items
        if item.name != name
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_root_file" in error_codes(result)


@pytest.mark.parametrize(
    "name",
    ["ICON0.PNG", "PARAM.SFO", "PS3LOGO.DAT"],
)
def test_empty_root_file(validator, valid_items, name):
    items = [
        make_item(name, 0) if item.name == name else item
        for item in valid_items
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert "empty_root_file" in error_codes(result)


def test_missing_usrdir(validator, valid_items):
    items = [
        item for item in valid_items
        if item.name != "USRDIR"
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_usrdir" in error_codes(result)


def test_usrdir_is_file(validator, valid_items):
    items = [
        make_item("USRDIR") if item.name == "USRDIR" else item
        for item in valid_items
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_usrdir" in error_codes(result)

def test_missing_songs_dta(validator, valid_items):
    items = [
        item for item in valid_items
        if not item.name.endswith("/songs.dta")
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_songs_dta" in error_codes(result)


def test_multiple_songs_dta(validator, valid_items):
    valid_items.append(
        make_item("USRDIR/OTHERPACK/songs/songs.dta")
    )

    result = validator.validate(valid_items)

    assert not result.is_valid
    assert "multiple_songs_dta" in error_codes(result)


@pytest.mark.parametrize(
    ("size", "expected_code"),
    [
        (0, "empty_songs_dta"),
        (8 * 1024**2 + 1, "songs_dta_too_large"),
    ],
)
def test_invalid_dta_size(
    validator,
    valid_items,
    size,
    expected_code,
):
    items = [
        make_item(item.name, size)
        if item.name.endswith("/songs.dta")
        else item
        for item in valid_items
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert expected_code in error_codes(result)


@pytest.mark.parametrize(
    "size",
    [1, 8 * 1024**2],
)
def test_valid_dta_size(validator, valid_items, size):
    items = [
        make_item(item.name, size)
        if item.name.endswith("/songs.dta")
        else item
        for item in valid_items
    ]

    result = validator.validate(items)

    assert result.is_valid

def test_missing_song_assets(validator, valid_items):
    items = [
        item for item in valid_items
        if not item.name.endswith(".mogg")
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_song_assets" in error_codes(result)


def test_empty_song_assets(validator, valid_items):
    items = [
        make_item(item.name, 0)
        if item.name.endswith(".mogg")
        else item
        for item in valid_items
    ]

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_song_assets" in error_codes(result)
    assert "unexpected_empty_file" in error_codes(result)


def test_assets_in_different_pack(validator, valid_items):
    items = [
        item for item in valid_items
        if not item.name.endswith(".mogg")
    ]

    items.append(
        make_item("USRDIR/OTHERPACK/songs/test/test.mogg")
    )

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_song_assets" in error_codes(result)


def test_empty_markers_not_sufficient(validator, valid_items):
    items = [
        item for item in valid_items
        if not item.name.endswith(".mogg")
    ]

    items.append(
        make_item(
            "USRDIR/TESTPACK/songs/test/test.mogg_ok",
            0,
        )
    )

    result = validator.validate(items)

    assert not result.is_valid
    assert "missing_song_assets" in error_codes(result)
    assert "unexpected_empty_file" not in error_codes(result)

@pytest.mark.parametrize(
    "filename",
    [
        "test.pan",
        "test.mid_ok",
        "test.mogg_ok",
        "test_weights.bin_ok",
    ],
)
def test_permitted_empty_file(
    validator,
    valid_items,
    filename,
):
    valid_items.append(
        make_item(
            f"USRDIR/TESTPACK/songs/test/gen/{filename}",
            0,
        )
    )

    result = validator.validate(valid_items)

    assert result.is_valid


@pytest.mark.parametrize(
    "filename",
    [
        "test.mogg",
        "test.mid.edat",
        "test.milo_ps3",
        "test.png_ps3",
        "test_weights.bin",
        "test.voc",
        "test.usr",
        "test.vnn",
        "test.xvocab",
    ],
)
def test_unexpected_empty_file(
    validator,
    valid_items,
    filename,
):
    valid_items.append(
        make_item(
            f"USRDIR/TESTPACK/songs/test/gen/{filename}",
            0,
        )
    )

    result = validator.validate(valid_items)

    assert not result.is_valid
    assert "unexpected_empty_file" in error_codes(result)
