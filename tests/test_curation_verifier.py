import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from rbmanager.models.extraction_result import ExtractionResult
from rbmanager.models.package_inspection_result import PackageInspectionResult
from rbmanager.models.package_item import PackageItem
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.curation_verifier import CurationVerifier
from rbmanager.services.curator import CurationError
from rbmanager.services.source_identity import SourceIdentityError
from rbmanager.services.workspace_manager import WorkspaceManager


class TestCurationVerifier(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        manager = WorkspaceManager(root / "workspace")
        self.service = CurationVerifier(manager)
        self.ws = manager.create()
        self.addCleanup(manager.cleanup, self.ws)
        self.source = root / "example.pkg"
        self.source.write_bytes(b"fixture")
        self.folder = Path("USRDIR/PACK/songs")
        self.dta = self.folder / "songs.dta"
        self.asset = self.folder / "one/one.mogg"
        self.out = self.ws.curated
        blocks = []
        for name in ("one", "two"):
            folder = self.ws.extracted / self.folder / name
            folder.mkdir(parents=True)
            for suffix in (".mogg", ".mid.edat"):
                (folder / (name + suffix)).write_bytes(b"abcd")
            blocks.append(
                f'({name}_v2 (name "Café") (artist "Artist") (song (name "songs/{name}/{name}")))'
            )
        path = self.ws.extracted / self.dta
        path.write_bytes("\r\n".join(blocks).encode("cp1252"))
        doc = self.service.curator.parser.parse_document(path)
        items = tuple(
            PackageItem(p.relative_to(self.ws.extracted).as_posix(), 0, p.stat().st_size, 3)
            for p in self.ws.extracted.rglob("*")
            if p.is_file()
        )
        inspection = PackageInspectionResult(
            ValidationResult(),
            items=items,
            songs=doc.songs,
            dta_path=self.dta.as_posix(),
            dta_encoding=doc.encoding,
        )
        self.result = ExtractionResult(
            self.source,
            self.service.identity.capture_path(self.source),
            self.ws,
            inspection,
            len(items),
            5,
            sum(item.data_size for item in items),
        )
        self.plan = self.service.plan(self.result, ["one_v2"])

    def run_selection(self):
        self.assertTrue(self.service.curate(self.result, self.plan).is_valid)

    def test_selection(self):
        self.run_selection()
        self.assertTrue((self.out / self.asset).is_file())
        self.assertFalse((self.out / self.folder / "two").exists())
        self.assertTrue((self.ws.extracted / self.folder / "two").is_dir())

    def test_keep_all(self):
        plan = self.service.plan(self.result, ["two_v2", "one_v2"])
        self.service.curate(self.result, plan)
        self.assertEqual(
            (self.out / self.dta).read_bytes(), (self.ws.extracted / self.dta).read_bytes()
        )

    def test_unowned(self):
        other = CurationVerifier(WorkspaceManager(self.ws.root.parent))
        with self.assertRaises(CurationError):
            other.curate(self.result, self.plan)

    def test_source_changed(self):
        self.source.write_bytes(b"replacement")
        with self.assertRaises(SourceIdentityError):
            self.run_selection()

    def test_changed_source_metadata(self):
        path = self.ws.extracted / self.dta
        path.write_bytes(path.read_bytes().replace(b"Artist", b"edited"))
        with self.assertRaisesRegex(CurationError, "inspection"):
            self.run_selection()

    def test_wrong_plan(self):
        with self.assertRaises(CurationError):
            self.service.curate(self.result, replace(self.plan, removed_directories=()))

    def test_missing_extracted_asset(self):
        (self.ws.extracted / self.asset).unlink()
        with self.assertRaises(CurationError):
            self.run_selection()

    def test_post_copy_failure(self):
        with (
            patch.object(self.service, "verify", side_effect=CurationError("failure")),
            self.assertRaises(CurationError),
        ):
            self.run_selection()
        self.assertFalse(self.out.exists())
        self.assertTrue(self.ws.extracted.exists())

    def test_existing_output_preserved(self):
        self.run_selection()
        with self.assertRaises(FileExistsError):
            self.run_selection()
        self.assertTrue((self.out / self.asset).exists())

    def test_same_size_corruption(self):
        self.run_selection()
        (self.out / self.asset).write_bytes(b"dcba")
        with self.assertRaisesRegex(CurationError, "differs"):
            self.service.verify(self.result, self.plan)

    def test_extra_file(self):
        self.run_selection()
        (self.out / "extra").touch()
        with self.assertRaisesRegex(CurationError, "unexpected_extracted_file"):
            self.service.verify(self.result, self.plan)

    def test_excluded_directory(self):
        self.run_selection()
        (self.out / self.folder / "two").mkdir()
        with self.assertRaisesRegex(CurationError, "unexpected_extracted_directory"):
            self.service.verify(self.result, self.plan)

    def test_missing_output_asset(self):
        self.run_selection()
        (self.out / self.asset).unlink()
        with self.assertRaisesRegex(CurationError, "missing_extracted_file"):
            self.service.verify(self.result, self.plan)

    def test_dta_corruption(self):
        self.run_selection()
        path = self.out / self.dta
        path.write_bytes(path.read_bytes().replace(b"Artist", b"edited"))
        with self.assertRaisesRegex(CurationError, "DTA bytes"):
            self.service.verify(self.result, self.plan)
