from dataclasses import replace

import pytest

from rbmanager.models.package_item import PackageItem
from rbmanager.models.song import Song
from rbmanager.services.song_asset_validator import SongAssetValidator

DTA_PATH = "USRDIR/TESTPACK/songs/songs.dta"
SONGS_ROOT = "USRDIR/TESTPACK/songs"
ASSET_BASE = f"{SONGS_ROOT}/test/test"


def make_file(name, size=1024, flags=0x80000003):
    return PackageItem(
        name=name,
        data_offset=0,
        data_size=size,
        flags=flags,
    )


@pytest.fixture
def validator():
    return SongAssetValidator()


@pytest.fixture
def song():
    return Song(
        identifier="test",
        title="Test Song",
        artist="Test Artist",
        asset_path="songs/test/test",
        raw_dta="(test)",
    )


@pytest.fixture
def items():
    return [
        make_file(f"{ASSET_BASE}.mogg"),
        make_file(
            f"{ASSET_BASE}.mid.edat",
            flags=0x80000002,
        ),
    ]


def test_accept_complete_assets(validator, song, items):
    result = validator.validate([song], items, DTA_PATH)

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


@pytest.mark.parametrize(
    "suffix",
    [".mogg", ".mid.edat"],
)
def test_reject_missing_required_asset(
    validator,
    song,
    items,
    suffix,
):
    remaining = [item for item in items if not item.name.endswith(suffix)]

    result = validator.validate(
        [song],
        remaining,
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.error_count == 1
    assert result.errors[0].code == "missing_required_song_asset"
    assert result.errors[0].path == f"{ASSET_BASE}{suffix}"


def test_reject_both_assets_missing(validator, song):
    result = validator.validate([song], [], DTA_PATH)

    assert not result.is_valid
    assert result.error_count == 2

    assert {error.path for error in result.errors} == {
        f"{ASSET_BASE}.mogg",
        f"{ASSET_BASE}.mid.edat",
    }


@pytest.mark.parametrize(
    "suffix",
    [".mogg", ".mid.edat"],
)
def test_reject_empty_required_asset(
    validator,
    song,
    items,
    suffix,
):
    modified = [
        replace(item, data_size=0) if item.name.endswith(suffix) else item for item in items
    ]

    result = validator.validate(
        [song],
        modified,
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.error_count == 1
    assert result.errors[0].code == "empty_required_song_asset"
    assert result.errors[0].path == f"{ASSET_BASE}{suffix}"


def test_accept_identifier_asset_name_difference(
    validator,
    song,
    items,
):
    modified = replace(
        song,
        identifier="different_identifier",
    )

    result = validator.validate(
        [modified],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0


def test_accept_different_directory_and_basename(
    validator,
    song,
):
    modified = replace(
        song,
        asset_path="songs/directory/basename",
    )

    base = f"{SONGS_ROOT}/directory/basename"

    items = [
        make_file(f"{base}.mogg"),
        make_file(f"{base}.mid.edat"),
    ]

    result = validator.validate(
        [modified],
        items,
        DTA_PATH,
    )

    assert result.is_valid


def test_reject_case_mismatched_filename(
    validator,
    song,
    items,
):
    modified = [
        replace(item, name=f"{ASSET_BASE}.MOGG") if item.name.endswith(".mogg") else item
        for item in items
    ]

    result = validator.validate(
        [song],
        modified,
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.error_count == 1
    assert result.errors[0].code == "missing_required_song_asset"


def test_reject_asset_in_wrong_directory(
    validator,
    song,
    items,
):
    modified = [
        replace(
            item,
            name=f"{SONGS_ROOT}/other/test.mogg",
        )
        if item.name.endswith(".mogg")
        else item
        for item in items
    ]

    result = validator.validate(
        [song],
        modified,
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.errors[0].code == "missing_required_song_asset"


def test_reject_directory_as_required_file(
    validator,
    song,
    items,
):
    modified = [
        replace(
            item,
            flags=0x80000004,
            data_size=0,
        )
        if item.name.endswith(".mogg")
        else item
        for item in items
    ]

    result = validator.validate(
        [song],
        modified,
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.errors[0].code == "missing_required_song_asset"


@pytest.mark.parametrize(
    "asset_path",
    [
        "../test",
        "/songs/test/test",
        "songs/../test",
        "songs/test",
        "songs/test/test/extra",
        "songs\\test\\test",
    ],
)
def test_reject_unsafe_asset_reference(
    validator,
    song,
    items,
    asset_path,
):
    modified = replace(
        song,
        asset_path=asset_path,
    )

    result = validator.validate(
        [modified],
        items,
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.error_count == 1
    assert result.errors[0].code == "invalid_song_asset_path"


def test_warn_about_alternate_midi_chart(
    validator,
    song,
    items,
):
    alternate = f"{ASSET_BASE}2x.mid.edat"

    items.append(make_file(alternate))

    result = validator.validate(
        [song],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 1
    assert result.warnings[0].code == "unreferenced_song_asset"
    assert result.warnings[0].path == alternate


def test_warn_about_unreferenced_mogg(
    validator,
    song,
    items,
):
    orphan = f"{SONGS_ROOT}/orphan/orphan.mogg"

    items.append(make_file(orphan))

    result = validator.validate(
        [song],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 1
    assert result.warnings[0].path == orphan


def test_ignore_optional_assets(
    validator,
    song,
    items,
):
    items.extend(
        [
            make_file(f"{ASSET_BASE}.milo_ps3"),
            make_file(f"{ASSET_BASE}.png_ps3"),
            make_file(f"{ASSET_BASE}.pan"),
            make_file(f"{ASSET_BASE}.voc"),
            make_file(f"{ASSET_BASE}.xvocab"),
        ]
    )

    result = validator.validate(
        [song],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0


def test_ignore_assets_outside_songs_root(
    validator,
    song,
    items,
):
    items.append(make_file("USRDIR/OTHERPACK/songs/other/other.mogg"))

    result = validator.validate(
        [song],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0


def test_ignore_similarly_named_sibling_directory(
    validator,
    song,
    items,
):
    items.append(make_file("USRDIR/TESTPACK/songs_backup/test/test.mogg"))

    result = validator.validate(
        [song],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0


def test_accept_shared_asset_path(
    validator,
    song,
    items,
):
    second = replace(
        song,
        identifier="alternate",
    )

    result = validator.validate(
        [song, second],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0


def test_accept_shared_asset_directory(
    validator,
    song,
    items,
):
    second = replace(
        song,
        identifier="alternate",
        asset_path="songs/test/alternate",
    )

    items.extend(
        [
            make_file(f"{SONGS_ROOT}/test/alternate.mogg"),
            make_file(f"{SONGS_ROOT}/test/alternate.mid.edat"),
        ]
    )

    result = validator.validate(
        [song, second],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0


def test_accept_multiple_independent_songs(
    validator,
    song,
    items,
):
    second = replace(
        song,
        identifier="second",
        asset_path="songs/second/second",
    )

    items.extend(
        [
            make_file(f"{SONGS_ROOT}/second/second.mogg"),
            make_file(f"{SONGS_ROOT}/second/second.mid.edat"),
        ]
    )

    result = validator.validate(
        [song, second],
        items,
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0


def test_collect_errors_across_multiple_songs(
    validator,
    song,
):
    second = replace(
        song,
        identifier="second",
        asset_path="songs/second/second",
    )

    result = validator.validate(
        [song, second],
        [],
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.error_count == 4


def test_collect_errors_and_warnings(
    validator,
    song,
):
    items = [
        make_file(f"{ASSET_BASE}.mogg"),
        make_file(f"{ASSET_BASE}2x.mid.edat"),
    ]

    result = validator.validate(
        [song],
        items,
        DTA_PATH,
    )

    assert not result.is_valid
    assert result.error_count == 1
    assert result.warning_count == 1


def test_warning_order_is_deterministic(
    validator,
    song,
    items,
):
    first = f"{SONGS_ROOT}/a/a.mogg"
    second = f"{SONGS_ROOT}/z/z.mid.edat"

    items.extend(
        [
            make_file(second),
            make_file(first),
        ]
    )

    result = validator.validate(
        [song],
        items,
        DTA_PATH,
    )

    assert result.is_valid

    assert [warning.path for warning in result.warnings] == [first, second]


def test_accept_iterables(
    validator,
    song,
    items,
):
    result = validator.validate(
        (entry for entry in [song]),
        (item for item in items),
        DTA_PATH,
    )

    assert result.is_valid
    assert result.warning_count == 0
