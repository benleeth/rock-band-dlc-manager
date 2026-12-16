import pytest

from rbmanager.models.package_item import PackageItem
from rbmanager.services.package_validator import PackageValidator

@pytest.fixture
def validator() -> PackageValidator:
    return PackageValidator()

SONG_PATH = "USRDIR/TESTPACK/songs/afterlife"

@pytest.mark.parametrize(
    ("name", "size", "flags"),
    [
        ("ICON0.PNG", 1024, 0x80000003),
        ("PARAM.SFO", 512, 0x80000003),
        ("PS3LOGO.DAT", 1024, 0x00000003),
        ("USRDIR", 0, 0x80000004),
        ("USRDIR/TESTPACK/songs/songs.dta", 4096, 0x80000003),
        (f"{SONG_PATH}/afterlife.mogg", 4096, 0x80000003),
        (f"{SONG_PATH}/afterlife.mid", 1024, 0x80000003),
        (f"{SONG_PATH}/afterlife.mid.edat", 1024, 0x80000002),
        (f"{SONG_PATH}/afterlife.mid.edat", 1024, 0x80000003),
        (f"{SONG_PATH}/gen/afterlife_weights.bin", 1024, 0x80000003),
        (f"{SONG_PATH}/gen/afterlife.milo_ps3", 1024, 0x80000003),
        (f"{SONG_PATH}/gen/afterlife.png_ps3", 1024, 0x80000003),
        (f"{SONG_PATH}/afterlife.mid_ok", 0, 0x80000003),
        (f"{SONG_PATH}/afterlife.mogg_ok", 0, 0x80000003),
        (f"{SONG_PATH}/gen/afterlife_weights.bin_ok", 0, 0x80000003),
    ],
)
def test_valid_item(validator, name, size, flags):
    assert validator.validate_item(name, size, flags) == ()

@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "../outside.txt",
        "/etc/passwd",
        "USRDIR/../../outside.txt",
        "USRDIR/../outside.txt",
        "USRDIR//songs",
        "USRDIR/./songs",
        "USRDIR/songs/",
        r"C:\Windows\file.txt",
        r"\\server\share\file.txt",
        r"USRDIR\file.txt",
        "USRDIR/file\x00.txt",
        "USRDIR/file\n.txt",
        "USRDIR/CON",
        "USRDIR/NUL.mogg",
        "USRDIR/COM1.mid",
        "USRDIR/LPT9.bin",
        "USRDIR/COM¹.mid",
        "USRDIR/CONIN$",
        "USRDIR/file.",
        "USRDIR/file ",
        "USRDIR/file:stream",
        "USRDIR/file?.txt",
    ],
)
def test_unsafe_path(validator, name):
    errors = validator.validate_item(name, 1024, 0x80000003)

    assert errors
    assert errors[0].code == "unsafe_path"

@pytest.mark.parametrize(
    ("name", "size", "flags", "expected_code"),
    [
        ("EBOOT.BIN", 1024, 0x80000003, "executable"),
        (f"{SONG_PATH}/payload.exe", 1024, 0x80000003, "executable"),
        (f"{SONG_PATH}/payload.self", 1024, 0x80000003, "executable"),
        (f"{SONG_PATH}/payload.sh", 1024, 0x80000003, "executable"),
        (f"{SONG_PATH}/payload.py", 1024, 0x80000003, "executable"),
        (f"{SONG_PATH}/payload.zip", 1024, 0x80000003, "unsupported_extension"),
        (f"{SONG_PATH}/payload.bin", 1024, 0x80000003, "unexpected_binary"),
        (f"{SONG_PATH}/payload.edat", 1024, 0x80000003, "unexpected_edat"),
        (f"{SONG_PATH}/afterlife.mid_ok", 1024, 0x80000003, "invalid_marker"),
        ("README.txt", 1024, 0x80000003, "unexpected_root_file"),
        ("USRDIR/unknown.mogg", 1024, 0x80000003, "unexpected_location"),
        ("USRDIR", 1024, 0x80000004, "invalid_directory"),
        ("UNKNOWN", 0, 0x80000004, "unexpected_directory"),
        ("ICON0.PNG", -1, 0x80000003, "invalid_size"),
        ("ICON0.PNG", 1024, 0x80000001, "unsupported_flags"),
        ("ICON0.PNG", 1024, 0x800000FF, "unsupported_flags"),
        ("ICON0.PNG", 1024, 0x80000002, "invalid_item_type"),
        (
            "USRDIR/CCF0099/license/rb1_export.txt.edat",
            1024,
            0x80000002,
            "unexpected_location",
        ),
    ],
)
def test_prohibited_content(
    validator,
    name,
    size,
    flags,
    expected_code,
):
    errors = validator.validate_item(name, size, flags)

    assert expected_code in {error.code for error in errors}

@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("ICON0.PNG", "ICON0.PNG"),
        (
            f"{SONG_PATH}/afterlife.mogg",
            f"{SONG_PATH}/AFTERLIFE.mogg",
        ),
        (
            f"{SONG_PATH}/caf\u00e9.mogg",
            f"{SONG_PATH}/cafe\u0301.mogg",
        ),
    ],
)
def test_duplicate_paths(validator, first, second):
    items = [
        make_item(first, 0, 1024, 0x80000003),
        make_item(second, 1024, 1024, 0x80000003),
    ]

    result = validator.validate_items(items)

    assert not result.is_valid
    assert "duplicate_path" in {
        error.code for error in result.errors
    }

def test_valid_package_items(validator):
    items = [
        make_item("ICON0.PNG", 0, 1024, 0x80000003),
        make_item("PARAM.SFO", 1024, 512, 0x80000003),
        make_item(f"{SONG_PATH}/afterlife.mogg", 1536, 4096, 0x80000003),
    ]

    result = validator.validate_items(items)

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


def test_multiple_validation_errors(validator):
    items = [
        make_item("EBOOT.BIN", 0, 1024, 0x80000003),
        make_item("../outside.txt", 1024, 1024, 0x80000003),
        make_item("unknown.exe", 2048, 1024, 0x80000003),
    ]

    result = validator.validate_items(items)

    assert not result.is_valid
    assert result.error_count == 3
    assert result.warning_count == 0

@pytest.mark.parametrize("reverse", [False, True])
def test_file_directory_collision(validator, reverse):
    items = [
        make_item(f"{SONG_PATH}/gen.mogg", 0, 1024, 0x80000003),
        make_item(f"{SONG_PATH}/gen.mogg/another.mid", 1024, 512, 0x80000003),
    ]

    if reverse:
        items.reverse()

    result = validator.validate_items(items)

    assert not result.is_valid
    assert "path_collision" in {
        error.code for error in result.errors
    }


def test_case_insensitive_path_collision(validator):
    items = [
        make_item(f"{SONG_PATH}/gen.mogg", 0, 1024, 0x80000003),
        make_item(f"{SONG_PATH}/GEN.MOGG/another.mid", 1024, 512, 0x80000003),
    ]

    result = validator.validate_items(items)

    assert not result.is_valid
    assert "path_collision" in {
        error.code for error in result.errors
    }


def test_nested_path_collision(validator):
    items = [
        make_item(f"{SONG_PATH}/gen.mogg", 0, 1024, 0x80000003),
        make_item(f"{SONG_PATH}/gen.mogg/nested/another.mid", 1024, 512, 0x80000003),
    ]

    result = validator.validate_items(items)

    assert not result.is_valid
    assert "path_collision" in {
        error.code for error in result.errors
    }


def test_valid_directory_hierarchy(validator):
    items = [
        make_item("USRDIR", 0, 0, 0x80000004),
        make_item("USRDIR/TESTPACK", 0, 0, 0x80000004),
        make_item("USRDIR/TESTPACK/songs", 0, 0, 0x80000004),
        make_item(SONG_PATH, 0, 0, 0x80000004),
        make_item(f"{SONG_PATH}/gen", 0, 0, 0x80000004),
        make_item(f"{SONG_PATH}/afterlife.mogg", 0, 1024, 0x80000003),
        make_item(f"{SONG_PATH}/gen/afterlife_weights.bin", 1024, 512, 0x80000003),
    ]

    assert validator.validate_items(items).is_valid


def test_implicit_directories_allowed(validator):
    items = [
        make_item(f"{SONG_PATH}/afterlife.mogg", 0, 1024, 0x80000003),
    ]

    assert validator.validate_items(items).is_valid

def make_item(
    name: str,
    offset: int = 0,
    size: int = 0,
    flags: int = 0x80000003,
) -> PackageItem:
    return PackageItem(
        name=name,
        data_offset=offset,
        data_size=size,
        flags=flags,
    )