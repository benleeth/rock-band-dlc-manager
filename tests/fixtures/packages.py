import struct
from io import BytesIO

from fixtures.sfo import build_sfo
from rbmanager.vendor.pykg import engine

DEFAULT_DTA_PAYLOAD = (
    b"(test\n"
    b'    (name "Test Song")\n'
    b'    (artist "Test Artist")\n'
    b"    (song\n"
    b'        (name "songs/test/test")\n'
    b"    )\n"
    b")"
)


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

    body = header + bytes(engine.PKG_DIGEST_BLOCK) + metadata + bytes(engine.PKG_DIGEST_BLOCK)

    return BytesIO(body + bytes(4096 - len(body)))


def replace_metadata_bytes(
    stream: BytesIO,
    offset: int,
    data: bytes,
) -> BytesIO:
    stream.seek(192 + offset)
    stream.write(data)
    stream.seek(0)

    return stream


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

    table = b"".join(struct.pack(engine.ITEM_FMT, *record) for record in records)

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


def build_named_package(
    names=None,
    **overrides,
):
    if names is None:
        names = [
            b"USRDIR",
            b"ICON0.PNG",
            b"PARAM.SFO",
            b"PS3LOGO.DAT",
        ]

    table_size = len(names) * engine.ITEM_RECORD_SIZE
    position = table_size

    records = []
    name_regions = []

    for index, name in enumerate(names):
        flags = 0x80000004 if index == 0 else 0x80000003

        records.append(
            (
                position,
                len(name),
                0,
                0,
                flags,
                0,
            )
        )

        name_regions.append((position, name))

        position += (len(name) + 15) & ~15

    fields = {"item_count": len(records)}
    fields.update(overrides)

    stream = build_package(**fields)
    header = engine.read_header(stream)

    payload = bytearray(position)

    for index, record in enumerate(records):
        struct.pack_into(
            engine.ITEM_FMT,
            payload,
            index * engine.ITEM_RECORD_SIZE,
            *record,
        )

    for offset, name in name_regions:
        payload[offset : offset + len(name)] = name

    encrypted = engine.crypt_stream(
        header,
        bytes(payload),
        0,
    )

    stream.seek(header["data_offset"])
    stream.write(encrypted)
    stream.seek(0)

    return stream


def build_dlc_package(
    entries: list[tuple[bytes, bytes, int]] | None = None,
    **overrides,
) -> BytesIO:
    if entries is None:
        entries = [
            (
                b"ICON0.PNG",
                b"\x89PNG\r\n\x1a\n" + b"icon",
                0x80000003,
            ),
            (
                b"PARAM.SFO",
                build_sfo(),
                0x80000003,
            ),
            (
                b"PS3LOGO.DAT",
                b"\x89PNG\r\n\x1a\n" + b"logo",
                0x80000003,
            ),
            (b"USRDIR", b"", 0x80000004),
            (b"USRDIR/TESTPACK", b"", 0x80000004),
            (b"USRDIR/TESTPACK/songs", b"", 0x80000004),
            (
                b"USRDIR/TESTPACK/songs/songs.dta",
                DEFAULT_DTA_PAYLOAD,
                0x80000003,
            ),
            (b"USRDIR/TESTPACK/songs/test", b"", 0x80000004),
            (
                b"USRDIR/TESTPACK/songs/test/test.mogg",
                b"\x0b\x00\x00\x00" + b"audio",
                0x80000003,
            ),
            (
                b"USRDIR/TESTPACK/songs/test/test.mid.edat",
                b"NPD\x00" + b"midi",
                0x80000002,
            ),
        ]

    def align(value: int) -> int:
        return (value + 15) & ~15

    table_size = len(entries) * engine.ITEM_RECORD_SIZE
    position = table_size

    name_regions = []
    data_regions = []
    records = []

    # Allocate filename regions.

    for name, _, _ in entries:
        name_regions.append((position, name))
        position = align(position + len(name))

    # Allocate file payload regions.

    for index, (name, data, flags) in enumerate(entries):
        name_offset, _ = name_regions[index]

        is_directory = (flags & 0xFF) == 0x04

        if is_directory:
            data_offset = 0
            data_size = 0
        else:
            data_offset = position
            data_size = len(data)

            data_regions.append((data_offset, data))

            position = align(position + data_size)

        records.append(
            (
                name_offset,
                len(name),
                data_offset,
                data_size,
                flags,
                0,
            )
        )

    # Construct the decrypted package data region.

    payload = bytearray(position)

    for index, record in enumerate(records):
        struct.pack_into(
            engine.ITEM_FMT,
            payload,
            index * engine.ITEM_RECORD_SIZE,
            *record,
        )

    for offset, name in name_regions:
        payload[offset : offset + len(name)] = name

    for offset, data in data_regions:
        payload[offset : offset + len(data)] = data

    # Construct the package header and encrypt the payload.

    overrides["item_count"] = len(entries)

    stream = build_package(**overrides)
    header = engine.read_header(stream)

    if len(payload) > header["data_size"]:
        raise ValueError("Fixture payload exceeds package data region.")

    encrypted = engine.crypt_stream(
        header,
        bytes(payload),
        0,
    )

    stream.seek(header["data_offset"])
    stream.write(encrypted)
    stream.seek(0)

    return stream
