from fixtures.packages import DEFAULT_DTA_PAYLOAD, build_dlc_package
from fixtures.sfo import build_sfo

from rbmanager.services.package_component_validator import (
    PackageComponentValidator,
)
from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.package_item_reader import PackageItemReader
from rbmanager.vendor.pykg import engine


def test_dlc_fixture_passes_inspection():
    stream = build_dlc_package()

    result = PackageInspector().inspect(stream)

    assert result.is_valid
    assert result.item_count == 10


def test_dlc_fixture_passes_component_validation():
    stream = build_dlc_package()

    inspection = PackageInspector().inspect(stream)

    assert inspection.is_valid

    result = PackageComponentValidator().validate(inspection.items)

    assert result.is_valid


def test_dlc_fixture_contains_file_payloads():
    stream = build_dlc_package()

    result = PackageInspector().inspect(stream)

    assert result.is_valid

    header = engine.read_header(stream)

    expected_payloads = {
        "ICON0.PNG": b"\x89PNG\r\n\x1a\n" + b"icon",
        "PARAM.SFO": build_sfo(),
        "PS3LOGO.DAT": b"\x89PNG\r\n\x1a\n" + b"logo",
        "USRDIR/TESTPACK/songs/songs.dta": DEFAULT_DTA_PAYLOAD,
        "USRDIR/TESTPACK/songs/test/test.mogg": (b"\x0b\x00\x00\x00" + b"audio"),
        "USRDIR/TESTPACK/songs/test/test.mid.edat": (b"NPD\x00" + b"midi"),
    }

    for item in result.items:
        if item.is_directory:
            assert item.data_size == 0
            continue

        expected = expected_payloads[item.name]

        assert item.data_size == len(expected)

        actual = engine.decrypt_region(
            stream,
            header,
            item.data_offset,
            item.data_size,
        )

        assert actual == expected


def test_dlc_fixture_custom_entries():
    stream = build_dlc_package(
        entries=[
            (b"USRDIR", b"", 0x80000004),
            (b"ICON0.PNG", b"custom icon", 0x80000003),
        ]
    )

    result = PackageItemReader().read(stream)

    assert result.is_valid
    assert result.item_count == 2

    item = next(item for item in result.items if item.name == "ICON0.PNG")

    assert item.data_size == len(b"custom icon")
