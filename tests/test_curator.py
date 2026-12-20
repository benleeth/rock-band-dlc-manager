import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rbmanager.services.curator import CurationError, PackageCurator


def block(identifier, asset):
    return f'({identifier} (name "Café") (artist "Artist") (song (name "{asset}")))\r\n'


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class TestCurator(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "extracted"
        self.target = self.root / "curated"
        self.songs = self.source / "USRDIR/PACK/songs"
        self.dta = self.songs / "songs.dta"
        self.curator = PackageCurator()
        self.first = block("first_v2", "songs/first/first")
        self.second = block("second", "songs/second/second")
        for name in ("first", "second"):
            directory = self.songs / name
            (directory / "gen").mkdir(parents=True)
            for ext in (".mid.edat", ".mogg"):
                (directory / (name + ext)).write_bytes(b"test")
            (directory / "gen/art.png_ps3").write_bytes(b"art")
        (self.source / "PARAM.SFO").write_bytes(b"root")
        self.dta.write_bytes((self.first + self.second).encode())

    def plan(self, *ids):
        return self.curator.plan(self.source, ids)

    def test_preview(self):
        plan = self.plan("first_v2")
        self.assertEqual((plan.original_count, plan.retained_count, plan.removed_count), (2, 1, 1))
        self.assertEqual(plan.removed_size, 11)
        self.assertEqual(plan.removed_directories, (self.songs / "second",))
        self.assertFalse(self.target.exists())

    def test_selective_copy(self):
        before = snapshot(self.source)
        plan = self.plan("first_v2")
        copied = []
        copy = shutil.copyfileobj

        def record(source, output, **kwargs):
            copied.append(Path(source.name))
            copy(source, output, **kwargs)

        with patch.object(shutil, "copyfileobj", record):
            self.curator.curate(plan, self.target)
        self.assertEqual(snapshot(self.source), before)
        expected = {p: data for p, data in before.items() if "second" not in p.parts}
        expected[self.dta.relative_to(self.source)] = (self.first + "\r\n").encode()
        self.assertEqual(snapshot(self.target), expected)
        self.assertFalse((self.target / "USRDIR/PACK/songs/second").exists())
        self.assertFalse(any("second" in p.parts for p in copied))

    def test_keep_all_preserves_order_and_bytes(self):
        plan = self.plan("second", "first_v2", "second")
        self.assertEqual(plan.removed_size, 0)
        self.curator.curate(plan, self.target)
        self.assertEqual(snapshot(self.source), snapshot(self.target))

    def test_cp1252(self):
        self.dta.write_bytes((self.first + self.second).encode("cp1252"))
        self.curator.curate(self.plan("second"), self.target)
        data = (self.target / self.dta.relative_to(self.source)).read_bytes()
        self.assertEqual(data, ("\r\n" + self.second).encode("cp1252"))

    def test_shared_directory(self):
        self.dta.write_text(self.first + block("second", "songs/first/alternate"))
        self.assertEqual(self.plan("second").removed_directories, ())

    def test_nested_directory(self):
        self.dta.write_text(self.first + block("second", "songs/first/gen/alternate"))
        self.assertEqual(self.plan("second").removed_directories, ())

    def test_empty_selection(self):
        with self.assertRaisesRegex(CurationError, "No songs selected"):
            self.plan()

    def test_unknown_identifier(self):
        with self.assertRaisesRegex(CurationError, "Unknown"):
            self.plan("first")

    def test_duplicate_identifier(self):
        self.dta.write_text(self.first * 2)
        with self.assertRaisesRegex(CurationError, "Duplicate"):
            self.plan("first_v2")

    def test_missing_metadata(self):
        self.dta.unlink()
        with self.assertRaisesRegex(CurationError, "No songs.dta"):
            self.plan("second")

    def test_ambiguous_metadata(self):
        (self.source / "songs.dta").touch()
        with self.assertRaisesRegex(CurationError, "Multiple"):
            self.plan("second")

    def test_invalid_asset_paths(self):
        for path in ("songs/../first", "/songs/first/first", "other/first/first", "songs/x"):
            with self.subTest(path=path), self.assertRaises(CurationError):
                self.dta.write_text(block("bad", path))
                self.plan("bad")

    def test_missing_assets(self):
        shutil.rmtree(self.songs / "first")
        with self.assertRaisesRegex(CurationError, "Missing asset directory"):
            self.plan("first_v2")

    def test_existing_destination(self):
        self.target.mkdir()
        with self.assertRaises(FileExistsError):
            self.curator.curate(self.plan("second"), self.target)
        self.assertTrue(self.target.is_dir())

    def test_nested_destination(self):
        with self.assertRaisesRegex(CurationError, "inside"):
            self.curator.curate(self.plan("second"), self.source / "copy")

    def test_stale_plan(self):
        plan = self.plan("second")
        self.dta.write_text(self.second)
        with self.assertRaisesRegex(CurationError, "plan changed"):
            self.curator.curate(plan, self.target)
        self.assertFalse(self.target.exists())

    def test_copy_failure(self):
        before = snapshot(self.source)
        with (
            patch.object(shutil, "copyfileobj", side_effect=OSError("disk full")),
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            self.curator.curate(self.plan("second"), self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(snapshot(self.source), before)

    def test_short_copy(self):
        with (
            patch.object(shutil, "copyfileobj", return_value=None),
            self.assertRaisesRegex(CurationError, "Incomplete copy"),
        ):
            self.curator.curate(self.plan("second"), self.target)
        self.assertFalse(self.target.exists())

    def test_redirected_asset(self):
        try:
            (self.songs / "link").symlink_to(self.root, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaisesRegex(CurationError, "Redirected"):
            self.plan("second")
