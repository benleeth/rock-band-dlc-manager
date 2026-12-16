from dataclasses import replace

import pytest

from fixtures.packages import build_dlc_package
from rbmanager.services.package_item_reader import PackageItemReader
from rbmanager.services.package_payload_reader import (
    PackagePayloadReader,
    PayloadReadError,
)
from rbmanager.vendor.pykg import engine


@pytest.fixture
def reader() -> PackagePayloadReader:
    return PackagePayloadReader()


@pytest.fixture
def package():
    stream = build_dlc_package(
        entries=[
            (b"USRDIR", b"", 0x80000004),
            (b"ICON0.PNG", b"icon", 0x80000003),
        ]
    )

    result = PackageItemReader().read(stream)

    assert result.is_valid

    header = result.header

    assert header is not None

    items = {
        item.name: item
        for item in result.items
    }

    return stream, header, items

def test_read_complete_payload(reader, package):
    stream, header, items = package

    result = reader.read(
        stream,
        header,
        items["ICON0.PNG"],
    )

    assert result == b"icon"


def test_read_partial_payload(reader, package):
    stream, header, items = package

    result = reader.read(
        stream,
        header,
        items["ICON0.PNG"],
        size=2,
    )

    assert result == b"ic"


def test_read_payload_with_offset(reader, package):
    stream, header, items = package

    result = reader.read(
        stream,
        header,
        items["ICON0.PNG"],
        offset=1,
        size=2,
    )

    assert result == b"co"


def test_read_remaining_payload(reader, package):
    stream, header, items = package

    result = reader.read(
        stream,
        header,
        items["ICON0.PNG"],
        offset=2,
    )

    assert result == b"on"


def test_read_prefix(reader, package):
    stream, header, items = package

    result = reader.read_prefix(
        stream,
        header,
        items["ICON0.PNG"],
        2,
    )

    assert result == b"ic"


def test_prefix_larger_than_payload(reader, package):
    stream, header, items = package

    result = reader.read_prefix(
        stream,
        header,
        items["ICON0.PNG"],
        32,
    )

    assert result == b"icon"

@pytest.mark.parametrize(
    ("offset", "size"),
    [
        (-1, 1),
        (5, 1),
        (0, -1),
        (0, 5),
        (3, 2),
        (4, 1),
    ],
)
def test_invalid_read_boundary(
    reader,
    package,
    offset,
    size,
):
    stream, header, items = package

    with pytest.raises(PayloadReadError):
        reader.read(
            stream,
            header,
            items["ICON0.PNG"],
            offset=offset,
            size=size,
        )


def test_negative_prefix_size(reader, package):
    stream, header, items = package

    with pytest.raises(PayloadReadError):
        reader.read_prefix(
            stream,
            header,
            items["ICON0.PNG"],
            -1,
        )


def test_directory_read_rejected(reader, package):
    stream, header, items = package

    with pytest.raises(PayloadReadError):
        reader.read(
            stream,
            header,
            items["USRDIR"],
        )

@pytest.mark.parametrize(
    "changes",
    [
        {"data_offset": -1},
        {"data_size": -1},
        {"data_offset": 999999},
        {"data_size": 999999},
    ],
)
def test_invalid_item_region(
    reader,
    package,
    changes,
):
    stream, header, items = package

    item = replace(
        items["ICON0.PNG"],
        **changes,
    )

    with pytest.raises(PayloadReadError):
        reader.read(
            stream,
            header,
            item,
            size=1,
        )

def test_read_size_limit(
    reader,
    package,
    monkeypatch,
):
    stream, header, items = package

    monkeypatch.setattr(
        reader,
        "MAX_READ_SIZE",
        2,
    )

    with pytest.raises(
        PayloadReadError,
        match="maximum permitted size",
    ):
        reader.read(
            stream,
            header,
            items["ICON0.PNG"],
        )


def test_truncated_payload(
    reader,
    package,
    monkeypatch,
):
    stream, header, items = package

    monkeypatch.setattr(
        engine,
        "decrypt_region",
        lambda *args, **kwargs: b"i",
    )

    with pytest.raises(
        PayloadReadError,
        match="incomplete",
    ):
        reader.read(
            stream,
            header,
            items["ICON0.PNG"],
        )


def test_empty_read_skips_decryption(
    reader,
    package,
    monkeypatch,
):
    stream, header, items = package

    def unexpected_decryption(*args, **kwargs):
        pytest.fail(
            "Empty reads must not trigger decryption."
        )

    monkeypatch.setattr(
        engine,
        "decrypt_region",
        unexpected_decryption,
    )

    result = reader.read(
        stream,
        header,
        items["ICON0.PNG"],
        size=0,
    )

    assert result == b""


def test_read_at_end_of_payload(reader, package):
    stream, header, items = package

    result = reader.read(
        stream,
        header,
        items["ICON0.PNG"],
        offset=4,
    )

    assert result == b""

def test_read_payload_from_inspection(reader):
    from rbmanager.services.package_inspector import (
        PackageInspector,
    )

    stream = build_dlc_package()

    result = PackageInspector().inspect(stream)

    assert result.is_valid
    assert result.header is not None

    item = next(
        item
        for item in result.items
        if item.name == "ICON0.PNG"
    )

    payload = reader.read(
        stream,
        result.header,
        item,
    )

    assert payload == b"\x89PNG\r\n\x1a\n" + b"icon"
