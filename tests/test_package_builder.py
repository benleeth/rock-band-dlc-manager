import tempfile
import unittest
from concurrent.futures import CancelledError
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fixtures.packages import build_dlc_package
from fixtures.sfo import build_sfo

from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.package_builder import PackageBuilder
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.repack_output import RepackOutputError
from rbmanager.services.workspace_manager import WorkspaceManager
from rbmanager.vendor.pykg import engine


def two_songs():
    file, directory = 0x80000003, 0x80000004
    png = b"\x89PNG\r\n\x1a\nimage"
    root = b"USRDIR/TESTPACK/songs"
    entries = [
        (b"ICON0.PNG", png, file),
        (b"PARAM.SFO", build_sfo(), file),
        (b"PS3LOGO.DAT", png, file),
        (b"USRDIR", b"", directory),
        (b"USRDIR/TESTPACK", b"", directory),
        (root, b"", directory),
    ]
    blocks = []
    for name in ("one", "two"):
        blocks.append(
            f'({name}_v2 (name "{name}") (artist "Artist") (song (name "songs/{name}/{name}")))'
        )
        folder = root + b"/" + name.encode()
        base = folder + b"/" + name.encode()
        entries.extend(
            [
                (folder, b"", directory),
                (base + b".mogg", b"\x0b\0\0\0" + name.encode(), file),
                (base + b".mid.edat", b"NPD\0midi", 0x80000002),
            ]
        )
    entries.append((root + b"/songs.dta", "\n".join(blocks).encode(), file))
    return build_dlc_package(entries=entries).getvalue()


class TestPackageBuilder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.manager = WorkspaceManager(root / "workspace")
        self.manager.root.mkdir()
        self.source = root / "original.pkg"
        self.original = two_songs()
        self.source.write_bytes(self.original)
        self.extraction = PackageExtractor(self.manager).extract(self.source)
        self.addCleanup(self.manager.cleanup, self.extraction.workspace)
        self.builder = PackageBuilder(self.manager)

    def prepare(self, *names):
        curator = CurationVerifier(self.manager)
        plan = curator.plan(self.extraction, names)
        curator.curate(self.extraction, plan)
        return PrepackagingValidator(self.manager).prepare(self.extraction, plan)

    def test_select_second_and_reextract(self):
        prepared = self.prepare("two_v2")
        with patch.object(engine, "collect_repack_items", side_effect=AssertionError):
            path = self.builder.build(prepared)
        result = PackageExtractor(self.manager).extract(path)
        self.addCleanup(self.manager.cleanup, result.workspace)
        self.assertEqual(result.inspection.songs, prepared.plan.retained_songs)
        self.assertFalse((result.destination / "USRDIR/TESTPACK/songs/one").exists())
        for record in prepared.files:
            self.assertEqual(
                (result.destination / record.name).read_bytes(),
                (self.extraction.workspace.curated / record.name).read_bytes(),
            )
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_keep_all(self):
        prepared = self.prepare("one_v2", "two_v2")
        path = self.builder.build(prepared)
        self.assertTrue(engine.verify_pkg_hash(path)[0])
        with self.assertRaises(FileExistsError):
            self.builder.build(prepared)

    def test_cancelled(self):
        prepared = self.prepare("one_v2")
        event = Event()
        event.set()
        with self.assertRaises(CancelledError):
            self.builder.build(prepared, cancel=event)

    def test_payload_mismatch(self):
        prepared = self.prepare("one_v2")
        with (
            patch.object(self.builder.reader, "iter_chunks", return_value=[b"wrong"]),
            self.assertRaisesRegex(RepackOutputError, "payload mismatch"),
        ):
            self.builder.build(prepared)
        self.assertEqual(list(self.extraction.workspace.output.iterdir()), [])
