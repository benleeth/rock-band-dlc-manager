import struct


def build_sfo(
    fields: dict[str, str | int] | None = None,
    *,
    version: int = 0x00000101,
) -> bytes:
    if fields is None:
        fields = {
            "CATEGORY": "GD",
            "PARENTAL_LEVEL": 5,
            "PS3_SYSTEM_VER": "01.9200",
            "TITLE": "Rock Band",
            "TITLE_ID": "BLUS30050",
            "VERSION": "01.00",
        }

    keys = bytearray()
    values = bytearray()
    entries = bytearray()

    for key, value in fields.items():
        key_offset = len(keys)
        keys.extend(key.encode("ascii") + b"\x00")

        data_offset = len(values)

        if isinstance(value, str):
            data_format = 0x0204
            raw = value.encode("utf-8") + b"\x00"
        else:
            data_format = 0x0404
            raw = struct.pack("<I", value)

        data_length = len(raw)
        max_length = (data_length + 3) & ~3

        values.extend(raw)
        values.extend(bytes(max_length - data_length))

        entries.extend(
            struct.pack(
                "<HHIII",
                key_offset,
                data_format,
                data_length,
                max_length,
                data_offset,
            )
        )

    key_table_offset = 20 + len(entries)
    data_table_offset = key_table_offset + len(keys)

    padding = (-data_table_offset) % 4
    keys.extend(bytes(padding))
    data_table_offset += padding

    header = struct.pack(
        "<4sIIII",
        b"\x00PSF",
        version,
        key_table_offset,
        data_table_offset,
        len(fields),
    )

    return header + entries + keys + values


def replace_sfo_bytes(
    data: bytes,
    offset: int,
    replacement: bytes,
) -> bytes:
    modified = bytearray(data)
    modified[offset : offset + len(replacement)] = replacement

    return bytes(modified)
