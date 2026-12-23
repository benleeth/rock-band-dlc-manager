from io import BytesIO
from unittest.mock import patch

import pytest
from fixtures.packages import build_dlc_package
from test_package_builder import two_songs

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.package_inspector import PackageInspector
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.workspace_manager import WorkspaceManager

GEN = "USRDIR/TESTPACK/songs/one/gen"
MILO = bytes.fromhex("afdebeca10080000")
PNG = b"\x89PNG\r\n\x1a\n"
PAIRS = {
    "one.milo_ps3.bak": (MILO + b"old", "one.milo_ps3", MILO + b"new"),
    "one_keep.png": (PNG + b"image", "one_keep.png_ps3", bytes.fromhex("01040800")),
}


def package(files, folder=GEN):
    def build(entries):
        entries.append((folder.encode(), b"", 0x80000004))
        for name, payload in files.items():
            entries.append((f"{folder}/{name}".encode(), payload, 0x80000003))
        return build_dlc_package(entries)

    with patch("test_package_builder.build_dlc_package", build):
        return two_songs()


def inspect(files, folder=GEN):
    return PackageInspector().inspect(BytesIO(package(files, folder)))


@pytest.mark.parametrize("name", PAIRS)
def test_companion_requires_valid_pair(name):
    extra, target, primary = PAIRS[name]
    result = inspect({name: extra, target: primary})
    assert result.is_valid, result.validation.errors
    assert [(w.code, w.path) for w in result.validation.warnings] == [
        ("extra_song_asset", f"{GEN}/{name}")
    ]
    assert not result.song_warnings
    for files in (
        {name: extra},
        {name: extra, target: b""},
        {name: extra, target: b"BAD!"},
        {name: b"", target: primary},
        {name: b"bad data", target: primary},
    ):
        assert not inspect(files).is_valid


@pytest.mark.parametrize(
    "name",
    [
        "one.bak",
        "two.milo_ps3.bak",
        "one.png",
        "two_keep.png",
        "one.milo_ps3.bak.bak",
        "one_keep.png.bak",
    ],
)
def test_unrelated_files(name):
    assert "unsupported_extension" in {i.code for i in inspect({name: PNG}).validation.errors}


def test_wrong_directory_and_undeclared_song():
    for folder in (GEN.replace("/gen", "/other"), GEN.replace("/one/", "/missing/")):
        stem = folder.split("/")[-2]
        result = inspect(
            {stem + "_keep.png": PNG, stem + "_keep.png_ps3": bytes.fromhex("01040800")}, folder
        )
        assert not result.is_valid


@pytest.mark.parametrize("selected", ["one_v2", "two_v2"])
def test_companions_follow_selection(tmp_path, selected):
    files = {}
    for name, (extra, target, primary) in PAIRS.items():
        files.update({name: extra, target: primary})
    source = tmp_path / "original.pkg"
    source.write_bytes(package(files))
    manager = WorkspaceManager(tmp_path / "workspace")
    manager.root.mkdir()
    extractor = PackageExtractor(manager)
    original = extractor.extract(source)
    try:
        curator = CurationVerifier(manager)
        plan = curator.plan(original, (selected,))
        curator.curate(original, plan)
        prepared = PrepackagingValidator(manager).prepare(original, plan)
        rebuilt = extractor.extract(PackageBuilder(manager).build(prepared))
        try:
            for name, data in files.items():
                path = rebuilt.destination / GEN / name
                if selected == "one_v2":
                    assert path.read_bytes() == data
                else:
                    assert not path.exists()
        finally:
            manager.cleanup(rebuilt.workspace)
    finally:
        manager.cleanup(original.workspace)
