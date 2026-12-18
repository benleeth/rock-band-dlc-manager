import pytest
from fixtures.packages import build_dlc_package

from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_payload_reader import (
    PackagePayloadReader,
    PayloadReadError,
)

MOGG_PATH = "USRDIR/TESTPACK/songs/test/test.mogg"
MOGG_PAYLOAD = b"\x0b\x00\x00\x00" + b"audio"


@pytest.fixture
def reader():
    return PackagePayloadReader()


@pytest.fixture
def package():
    stream = build_dlc_package()
    result = PackageInspector().inspect(stream)

    assert result.is_valid
    assert result.header is not None

    return stream, result


@pytest.mark.parametrize(
    "chunk_size",
    [1, 2, 3, 4, 8, 9, 16, 1024],
)
def test_stream_complete_payload(
    reader,
    package,
    chunk_size,
):
    stream, result = package

    item = next(item for item in result.items if item.name == MOGG_PATH)

    chunks = list(
        reader.iter_chunks(
            stream,
            result.header,
            item,
            chunk_size=chunk_size,
        )
    )

    assert b"".join(chunks) == MOGG_PAYLOAD

    assert all(0 < len(chunk) <= chunk_size for chunk in chunks)


def test_stream_partial_final_chunk(reader, package):
    stream, result = package

    item = next(item for item in result.items if item.name == MOGG_PATH)

    chunks = list(
        reader.iter_chunks(
            stream,
            result.header,
            item,
            chunk_size=4,
        )
    )

    assert [len(chunk) for chunk in chunks] == [4, 4, 1]


def test_stream_default_chunk_size(reader, package):
    stream, result = package

    item = next(item for item in result.items if item.name == MOGG_PATH)

    chunks = list(
        reader.iter_chunks(
            stream,
            result.header,
            item,
        )
    )

    assert chunks == [MOGG_PAYLOAD]


@pytest.mark.parametrize(
    "chunk_size",
    [
        0,
        -1,
        PackagePayloadReader.MAX_READ_SIZE + 1,
    ],
)
def test_reject_invalid_chunk_size(
    reader,
    package,
    chunk_size,
):
    stream, result = package

    item = next(item for item in result.items if item.name == MOGG_PATH)

    with pytest.raises(PayloadReadError):
        list(
            reader.iter_chunks(
                stream,
                result.header,
                item,
                chunk_size=chunk_size,
            )
        )


def test_reject_directory_stream(reader, package):
    stream, result = package

    directory = next(item for item in result.items if item.is_directory)

    with pytest.raises(PayloadReadError):
        list(
            reader.iter_chunks(
                stream,
                result.header,
                directory,
            )
        )


def test_stream_reads_lazily(
    reader,
    package,
    monkeypatch,
):
    stream, result = package

    item = next(item for item in result.items if item.name == MOGG_PATH)

    reads = []
    original_read = reader.read

    def read(stream, header, item, *, offset=0, size=None):
        reads.append((offset, size))

        return original_read(
            stream,
            header,
            item,
            offset=offset,
            size=size,
        )

    monkeypatch.setattr(reader, "read", read)

    chunks = reader.iter_chunks(
        stream,
        result.header,
        item,
        chunk_size=4,
    )

    assert reads == []

    assert next(chunks) == MOGG_PAYLOAD[:4]
    assert reads == [(0, 0), (0, 4)]

    assert next(chunks) == MOGG_PAYLOAD[4:8]
    assert reads == [(0, 0), (0, 4), (4, 4)]

    assert next(chunks) == MOGG_PAYLOAD[8:]

    with pytest.raises(StopIteration):
        next(chunks)
