from dataclasses import replace

import pytest

from rbmanager.models.song import Song
from rbmanager.services.dta_content_validator import DtaContentValidator


@pytest.fixture
def validator():
    return DtaContentValidator()


@pytest.fixture
def song():
    return Song(
        identifier="test",
        title="Test Song",
        artist="Test Artist",
        asset_path="songs/test/test",
        raw_dta="(test)",
    )


def test_accept_valid_song(validator, song):
    result = validator.validate([song])

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


def test_reject_empty_collection(validator):
    result = validator.validate([])

    assert not result.is_valid
    assert result.errors[0].code == "empty_song_collection"


def test_accept_multiple_songs(validator, song):
    second = replace(
        song,
        identifier="second",
        asset_path="songs/second/second",
    )

    result = validator.validate([song, second])

    assert result.is_valid


def test_accept_generator(validator, song):
    result = validator.validate(item for item in [song])

    assert result.is_valid


@pytest.mark.parametrize(
    "identifier",
    [
        "",
        " ",
        "test song",
        "test/song",
        "test\\song",
        "test(song",
        "test)song",
        'test"song',
        "test'song",
        "test;song",
        "test\x00song",
        "test\nsong",
        "test\tsong",
        ".",
        "..",
    ],
)
def test_reject_invalid_identifier(
    validator,
    song,
    identifier,
):
    result = validator.validate([replace(song, identifier=identifier)])

    assert not result.is_valid
    assert result.errors[0].code == "invalid_song_identifier"


@pytest.mark.parametrize(
    "identifier",
    [
        "test",
        "test_song",
        "test-song",
        "21stcentdigiboy",
        "tbrb_abbeyroadmedleyv2",
        "TestSong",
    ],
)
def test_accept_valid_identifier(
    validator,
    song,
    identifier,
):
    result = validator.validate([replace(song, identifier=identifier)])

    assert result.is_valid


def test_reject_duplicate_identifier(validator, song):
    result = validator.validate([song, song])

    assert not result.is_valid
    assert result.errors[0].code == "duplicate_song_identifier"


def test_reject_case_insensitive_duplicate(validator, song):
    second = replace(song, identifier="TEST")

    result = validator.validate([song, second])

    assert not result.is_valid
    assert result.errors[0].code == "duplicate_song_identifier"


def test_reject_unicode_normalized_duplicate(validator, song):
    first = replace(song, identifier="caf\u00e9")
    second = replace(song, identifier="cafe\u0301")

    result = validator.validate([first, second])

    assert not result.is_valid
    assert result.errors[0].code == "duplicate_song_identifier"


@pytest.mark.parametrize("title", ["", " ", "\t\n"])
def test_reject_empty_title(validator, song, title):
    result = validator.validate([replace(song, title=title)])

    assert not result.is_valid
    assert result.errors[0].code == "empty_song_title"


@pytest.mark.parametrize("artist", ["", " ", "\t\n"])
def test_reject_empty_artist(validator, song, artist):
    result = validator.validate([replace(song, artist=artist)])

    assert not result.is_valid
    assert result.errors[0].code == "empty_song_artist"


@pytest.mark.parametrize(
    "asset_path",
    [
        "",
        "songs",
        "songs/test",
        "songs/test/test/extra",
        "assets/test/test",
        "Songs/test/test",
        "/songs/test/test",
        "../songs/test/test",
        "songs/../test",
        "songs/./test",
        "songs//test",
        "songs/test/",
        "songs\\test\\test",
        "C:/songs/test/test",
        "songs/test/test\x00",
        "songs/test/test\n",
        "songs/CON/test",
        "songs/test/NUL",
        "songs/test/test.",
        "songs/test/test ",
    ],
)
def test_reject_invalid_asset_path(
    validator,
    song,
    asset_path,
):
    result = validator.validate([replace(song, asset_path=asset_path)])

    assert not result.is_valid
    assert result.errors[0].code == "invalid_song_asset_path"


@pytest.mark.parametrize(
    "asset_path",
    [
        "songs/test/test",
        "songs/test_song/test_song",
        "songs/test-song/test-song",
        "songs/directory/different_basename",
        "songs/TestSong/TestSong",
    ],
)
def test_accept_valid_asset_path(
    validator,
    song,
    asset_path,
):
    result = validator.validate([replace(song, asset_path=asset_path)])

    assert result.is_valid


@pytest.mark.parametrize(
    ("identifier", "asset_path"),
    [
        ("giveiteway", "songs/giveitaway/giveitaway"),
        ("espoonman", "songs/spoonman/spoonman"),
        (
            "tbrb_abbeyroadmedleyv2",
            "songs/tbrb_abbeyroadmedley/tbrb_abbeyroadmedley",
        ),
    ],
)
def test_accept_identifier_asset_name_difference(
    validator,
    song,
    identifier,
    asset_path,
):
    result = validator.validate(
        [
            replace(
                song,
                identifier=identifier,
                asset_path=asset_path,
            )
        ]
    )

    assert result.is_valid


def test_accept_shared_asset_path(validator, song):
    second = replace(song, identifier="alternate")

    result = validator.validate([song, second])

    assert result.is_valid


def test_accept_shared_asset_directory(validator, song):
    second = replace(
        song,
        identifier="alternate",
        asset_path="songs/test/alternate",
    )

    result = validator.validate([song, second])

    assert result.is_valid


def test_collect_multiple_errors(validator, song):
    invalid = replace(
        song,
        identifier="",
        title="",
        artist="",
        asset_path="../test",
    )

    result = validator.validate([invalid])

    assert not result.is_valid
    assert result.error_count == 4

    assert {error.code for error in result.errors} == {
        "invalid_song_identifier",
        "empty_song_title",
        "empty_song_artist",
        "invalid_song_asset_path",
    }


def test_preserve_original_song(validator, song):
    original = replace(
        song,
        identifier="TestSong",
        title="  Test Song  ",
        artist="  Test Artist  ",
    )

    result = validator.validate([original])

    assert result.is_valid
    assert original.identifier == "TestSong"
    assert original.title == "  Test Song  "
    assert original.artist == "  Test Artist  "
