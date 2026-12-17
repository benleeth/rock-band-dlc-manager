from dataclasses import replace

import pytest
from fixtures.packages import DEFAULT_DTA_PAYLOAD, build_dlc_package

from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_payload_reader import PayloadReadError

DTA_PATH = "USRDIR/TESTPACK/songs/songs.dta"
MOGG_PATH = "USRDIR/TESTPACK/songs/test/test.mogg"
MIDI_PATH = "USRDIR/TESTPACK/songs/test/test.mid.edat"


@pytest.fixture
def inspector():
    return PackageInspector()


def inspect_with_dta(inspector, monkeypatch, payload):
    original_read = inspector.payload_reader.read

    def read(stream, header, item, *, offset=0, size=None):
        if item.name == DTA_PATH and size is None:
            return payload

        return original_read(
            stream,
            header,
            item,
            offset=offset,
            size=size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read",
        read,
    )

    return inspector.inspect(build_dlc_package())


def assert_rejected(result, code):
    assert not result.is_valid
    assert code in {error.code for error in result.validation.errors}

    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.songs == ()
    assert result.song_count == 0
    assert result.dta_path is None
    assert result.dta_encoding is None


def test_inspector_exposes_validated_songs(inspector):
    result = inspector.inspect(build_dlc_package())

    assert result.is_valid
    assert result.song_count == 1
    assert result.dta_path == DTA_PATH
    assert result.dta_encoding == "utf-8"

    song = result.songs[0]

    assert song.identifier == "test"
    assert song.title == "Test Song"
    assert song.artist == "Test Artist"
    assert song.asset_path == "songs/test/test"


@pytest.mark.parametrize(
    "encoding",
    ["utf-8", "cp1252"],
)
def test_inspector_supports_dta_encodings(
    inspector,
    monkeypatch,
    encoding,
):
    payload = DEFAULT_DTA_PAYLOAD.decode("utf-8").replace("Test Song", "Caf\u00e9").encode(encoding)

    result = inspect_with_dta(
        inspector,
        monkeypatch,
        payload,
    )

    assert result.is_valid
    assert result.dta_encoding == encoding
    assert result.songs[0].title == "Caf\u00e9"


def test_inspector_rejects_invalid_dta_encoding(
    inspector,
    monkeypatch,
):
    result = inspect_with_dta(
        inspector,
        monkeypatch,
        b"\x81",
    )

    assert_rejected(result, "invalid_dta_encoding")


@pytest.mark.parametrize(
    "payload",
    [
        b"(test",
        b"(test)",
        DEFAULT_DTA_PAYLOAD + b")",
    ],
)
def test_inspector_rejects_malformed_dta(
    inspector,
    monkeypatch,
    payload,
):
    result = inspect_with_dta(
        inspector,
        monkeypatch,
        payload,
    )

    assert_rejected(result, "invalid_dta_structure")


def test_inspector_rejects_empty_song_collection(
    inspector,
    monkeypatch,
):
    result = inspect_with_dta(
        inspector,
        monkeypatch,
        b"; No song definitions",
    )

    assert_rejected(result, "empty_song_collection")


def test_inspector_rejects_duplicate_song_identifiers(
    inspector,
    monkeypatch,
):
    payload = DEFAULT_DTA_PAYLOAD + b"\n" + DEFAULT_DTA_PAYLOAD

    result = inspect_with_dta(
        inspector,
        monkeypatch,
        payload,
    )

    assert_rejected(result, "duplicate_song_identifier")


def test_inspector_rejects_unsafe_asset_path(
    inspector,
    monkeypatch,
):
    payload = DEFAULT_DTA_PAYLOAD.replace(
        b"songs/test/test",
        b"songs/../test",
    )

    result = inspect_with_dta(
        inspector,
        monkeypatch,
        payload,
    )

    assert_rejected(result, "invalid_song_asset_path")


def test_inspector_accepts_identifier_asset_difference(
    inspector,
    monkeypatch,
):
    payload = DEFAULT_DTA_PAYLOAD.replace(
        b"(test\n",
        b"(different_identifier\n",
    )

    result = inspect_with_dta(
        inspector,
        monkeypatch,
        payload,
    )

    assert result.is_valid
    assert result.songs[0].identifier == "different_identifier"
    assert result.songs[0].asset_path == "songs/test/test"


def test_inspector_rejects_missing_song_assets(
    inspector,
    monkeypatch,
):
    payload = DEFAULT_DTA_PAYLOAD.replace(
        b"songs/test/test",
        b"songs/missing/missing",
    )

    result = inspect_with_dta(
        inspector,
        monkeypatch,
        payload,
    )

    assert_rejected(result, "missing_required_song_asset")

    missing = {
        error.path
        for error in result.validation.errors
        if error.code == "missing_required_song_asset"
    }

    assert missing == {
        "USRDIR/TESTPACK/songs/missing/missing.mogg",
        "USRDIR/TESTPACK/songs/missing/missing.mid.edat",
    }


@pytest.mark.parametrize(
    "exception",
    [
        PayloadReadError("Incomplete payload."),
        OSError("Unable to read package."),
    ],
)
def test_inspector_handles_dta_read_failure(
    inspector,
    monkeypatch,
    exception,
):
    original_read = inspector.payload_reader.read

    def read(stream, header, item, *, offset=0, size=None):
        if item.name == DTA_PATH and size is None:
            raise exception

        return original_read(
            stream,
            header,
            item,
            offset=offset,
            size=size,
        )

    monkeypatch.setattr(
        inspector.payload_reader,
        "read",
        read,
    )

    result = inspector.inspect(build_dlc_package())

    assert_rejected(result, "dta_read_failed")


def test_inspector_preserves_asset_warnings(
    inspector,
    monkeypatch,
):
    original_read = inspector.reader.read

    def read(stream):
        result = original_read(stream)

        midi = next(item for item in result.items if item.name == MIDI_PATH)

        alternate = replace(
            midi,
            name=("USRDIR/TESTPACK/songs/test/test2x.mid.edat"),
        )

        return replace(
            result,
            items=result.items + (alternate,),
        )

    monkeypatch.setattr(
        inspector.reader,
        "read",
        read,
    )

    result = inspector.inspect(build_dlc_package())

    assert result.is_valid
    assert result.song_count == 1
    assert result.validation.warning_count == 1

    warning = result.validation.warnings[0]

    assert warning.code == "unreferenced_song_asset"
    assert warning.path == ("USRDIR/TESTPACK/songs/test/test2x.mid.edat")


def test_inspector_skips_assets_after_invalid_dta(
    inspector,
    monkeypatch,
):
    def validate(*args, **kwargs):
        pytest.fail("Asset validation ran after DTA validation failed.")

    monkeypatch.setattr(
        inspector.asset_validator,
        "validate",
        validate,
    )

    result = inspect_with_dta(
        inspector,
        monkeypatch,
        b"; No song definitions",
    )

    assert_rejected(result, "empty_song_collection")


def test_inspector_skips_dta_after_invalid_package(
    inspector,
    monkeypatch,
):
    def validate(*args, **kwargs):
        pytest.fail("DTA validation ran after package validation failed.")

    monkeypatch.setattr(
        inspector,
        "_validate_dta",
        validate,
    )

    result = inspector.inspect(build_dlc_package(content_id=b"INVALID"))

    assert_rejected(result, "invalid_content_id")
