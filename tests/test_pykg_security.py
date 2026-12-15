from pathlib import Path

import pytest

from rbmanager.vendor.pykg.engine import safe_extract_path

def test_safe_relative_path(tmp_path: Path):
    result = safe_extract_path(
        tmp_path,
        "USRDIR/songs/song/songs.dta",
    )

    assert result == (
        tmp_path / "USRDIR/songs/song/songs.dta"
    ).resolve()


def test_windows_separators(tmp_path: Path):
    result = safe_extract_path(
        tmp_path,
        r"USRDIR\songs\songs.dta",
    )

    assert result == (
        tmp_path / "USRDIR/songs/songs.dta"
    ).resolve()


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "../outside.txt",
        "../../outside.txt",
        "USRDIR/../../outside.txt",
        "USRDIR/../outside.txt",
        "/etc/passwd",
        r"..\outside.txt",
        r"C:\Windows\file.txt",
        "C:outside.txt",
        r"\\server\share\file.txt",
        "invalid\x00name",
    ],
)
def test_unsafe_paths_rejected(tmp_path: Path, name: str):
    with pytest.raises(ValueError):
        safe_extract_path(tmp_path, name)


def test_symlink_rejected(tmp_path: Path):
    root = tmp_path / "extraction"
    outside = tmp_path / "outside"

    root.mkdir()
    outside.mkdir()

    (root / "link").symlink_to(
        outside,
        target_is_directory=True,
    )

    with pytest.raises(ValueError):
        safe_extract_path(root, "link/file.txt")
