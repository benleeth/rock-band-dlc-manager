import struct

import pytest
from fixtures.sfo import build_sfo, replace_sfo_bytes

from rbmanager.parsers.sfo import SfoParseError, SfoParser


@pytest.fixture
def parser() -> SfoParser:
    return SfoParser()


def test_parse_valid_sfo(parser):
    document = parser.parse(build_sfo())

    assert document.version == 0x00000101
    assert document.entry_count == 6
    assert document.title == "Rock Band"
    assert document.title_id == "BLUS30050"
    assert document.category == "GD"
    assert document.fields["PARENTAL_LEVEL"] == 5
    assert document.fields["PS3_SYSTEM_VER"] == "01.9200"
    assert document.fields["VERSION"] == "01.00"


def test_parse_rock_band_3_sfo(parser):
    data = build_sfo(
        {
            "TITLE": "Rock Band 3",
            "TITLE_ID": "BLUS30463",
            "CATEGORY": "GD",
        }
    )

    document = parser.parse(data)

    assert document.title == "Rock Band 3"
    assert document.title_id == "BLUS30463"
    assert document.entry_count == 3


def test_parse_unicode_string(parser):
    document = parser.parse(build_sfo({"TITLE": "Rock Band – Édition"}))

    assert document.title == "Rock Band – Édition"


def test_parse_empty_string(parser):
    document = parser.parse(build_sfo({"TITLE": ""}))

    assert document.title == ""


def test_parse_unsigned_integer(parser):
    document = parser.parse(build_sfo({"VALUE": 0xFFFFFFFF}))

    assert document.fields["VALUE"] == 0xFFFFFFFF


def test_fields_are_immutable(parser):
    document = parser.parse(build_sfo())

    with pytest.raises(TypeError):
        document.fields["TITLE"] = "Modified"


def test_missing_optional_properties(parser):
    document = parser.parse(build_sfo({"PARENTAL_LEVEL": 5}))

    assert document.title is None
    assert document.title_id is None
    assert document.category is None


def test_non_string_properties(parser):
    document = parser.parse(
        build_sfo(
            {
                "TITLE": 1,
                "TITLE_ID": 2,
                "CATEGORY": 3,
            }
        )
    )

    assert document.title is None
    assert document.title_id is None
    assert document.category is None


@pytest.mark.parametrize("size", [0, 4, 19])
def test_reject_incomplete_header(parser, size):
    with pytest.raises(
        SfoParseError,
        match="Incomplete SFO header",
    ):
        parser.parse(build_sfo()[:size])


def test_reject_oversized_sfo(parser):
    data = build_sfo().ljust(
        parser.MAX_FILE_SIZE + 1,
        b"\x00",
    )

    with pytest.raises(
        SfoParseError,
        match="SFO exceeds permitted size",
    ):
        parser.parse(data)


@pytest.mark.parametrize(
    ("offset", "replacement", "message"),
    [
        (0, b"BAD!", "Invalid SFO signature"),
        (4, struct.pack("<I", 0), "Unsupported SFO version"),
        (16, struct.pack("<I", 0), "Invalid SFO entry count"),
        (16, struct.pack("<I", 129), "Invalid SFO entry count"),
        (8, struct.pack("<I", 19), "Invalid SFO table boundaries"),
        (12, struct.pack("<I", 116), "Invalid SFO table boundaries"),
        (12, struct.pack("<I", 99999), "Invalid SFO table boundaries"),
        (12, struct.pack("<I", 181), "Unaligned SFO data table"),
    ],
)
def test_reject_invalid_header(
    parser,
    offset,
    replacement,
    message,
):
    data = replace_sfo_bytes(
        build_sfo(),
        offset,
        replacement,
    )

    with pytest.raises(SfoParseError, match=message):
        parser.parse(data)


@pytest.mark.parametrize(
    ("offset", "replacement", "message"),
    [
        (20, struct.pack("<H", 65535), "Invalid SFO key offset"),
        (22, struct.pack("<H", 0xFFFF), "Unsupported SFO data format"),
        (24, struct.pack("<I", 0), "Invalid SFO value length"),
        (24, struct.pack("<I", 5), "Invalid SFO value length"),
        (28, struct.pack("<I", 99999), "SFO value exceeds data boundaries"),
        (32, struct.pack("<I", 1), "Unaligned SFO value"),
        (32, struct.pack("<I", 99996), "SFO value exceeds data boundaries"),
    ],
)
def test_reject_invalid_entry(
    parser,
    offset,
    replacement,
    message,
):
    data = replace_sfo_bytes(
        build_sfo(),
        offset,
        replacement,
    )

    with pytest.raises(SfoParseError, match=message):
        parser.parse(data)


def test_reject_duplicate_keys(parser):
    data = replace_sfo_bytes(
        build_sfo(),
        36,
        struct.pack("<H", 0),
    )

    with pytest.raises(SfoParseError, match="Duplicate SFO key"):
        parser.parse(data)


def test_reject_overlapping_keys(parser):
    data = replace_sfo_bytes(
        build_sfo(),
        36,
        struct.pack("<H", 1),
    )

    with pytest.raises(
        SfoParseError,
        match="Overlapping SFO key regions",
    ):
        parser.parse(data)


def test_reject_overlapping_data(parser):
    data = replace_sfo_bytes(
        build_sfo(),
        48,
        struct.pack("<I", 0),
    )

    with pytest.raises(
        SfoParseError,
        match="Overlapping SFO data regions",
    ):
        parser.parse(data)


@pytest.mark.parametrize(
    "key",
    ["", "title", "TITLE-ID", "TITLE ID", "A" * 129],
)
def test_reject_invalid_key_names(parser, key):
    with pytest.raises(SfoParseError):
        parser.parse(build_sfo({key: "value"}))


def test_reject_invalid_key_encoding(parser):
    data = build_sfo()
    key_offset = struct.unpack_from("<I", data, 8)[0]

    data = replace_sfo_bytes(data, key_offset, b"\xff")

    with pytest.raises(
        SfoParseError,
        match="Invalid SFO key encoding",
    ):
        parser.parse(data)


def test_reject_unterminated_key(parser):
    data = build_sfo()

    key_offset, data_offset = struct.unpack_from("<II", data, 8)

    data = replace_sfo_bytes(
        data,
        key_offset,
        b"A" * (data_offset - key_offset),
    )

    with pytest.raises(
        SfoParseError,
        match="Unterminated or oversized SFO key",
    ):
        parser.parse(data)


@pytest.mark.parametrize(
    ("replacement", "message"),
    [
        (b"GDX", "Unterminated SFO string"),
        (b"G\x00\x00", "Embedded null in SFO string"),
        (b"\xffD\x00", "Invalid SFO string encoding"),
    ],
)
def test_reject_invalid_string(
    parser,
    replacement,
    message,
):
    data = build_sfo()
    data_offset = struct.unpack_from("<I", data, 12)[0]

    data = replace_sfo_bytes(
        data,
        data_offset,
        replacement,
    )

    with pytest.raises(SfoParseError, match=message):
        parser.parse(data)


def test_reject_invalid_integer_length(parser):
    data = build_sfo({"PARENTAL_LEVEL": 5})

    data = replace_sfo_bytes(
        data,
        24,
        struct.pack("<I", 3),
    )

    with pytest.raises(
        SfoParseError,
        match="Invalid SFO integer length",
    ):
        parser.parse(data)


def test_reject_truncated_data_table(parser):
    data = build_sfo()[:-1]

    with pytest.raises(
        SfoParseError,
        match="SFO value exceeds data boundaries",
    ):
        parser.parse(data)
