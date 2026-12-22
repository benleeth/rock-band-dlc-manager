import unittest

import test_curation_verifier as fixtures

from rbmanager.services.curator import CurationError
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.repack_inputs import RepackInputs
from rbmanager.services.source_identity import SourceIdentityError


class TestRepackInputs(unittest.TestCase):
    def setUp(self):
        case = fixtures.TestCurationVerifier()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.run_selection()
        self.case = case
        manager = case.service.manager
        prepared = PrepackagingValidator(manager).prepare(case.result, case.plan)
        self.reader = RepackInputs(manager, prepared)
        self.name = case.asset.as_posix()

    def test_order_and_curated_sizes(self):
        entries = self.reader.entries
        expected = [
            item.name for item in self.case.result.inspection.items if "/two/" not in item.name
        ]
        self.assertEqual([entry.name for entry in entries], expected)
        for entry in entries:
            self.assertEqual(entry.size, (self.case.out / entry.name).stat().st_size)

    def test_two_passes(self):
        for _ in range(2):
            for entry in self.reader.entries:
                actual = b"".join(self.reader.chunks(entry.name, 3))
                self.assertEqual(actual, (self.case.out / entry.name).read_bytes())
        self.assertTrue(self.reader.revalidate().is_valid)

    def test_excluded_file(self):
        with self.assertRaises(CurationError):
            list(self.reader.chunks("USRDIR/PACK/songs/two/two.mogg"))

    def test_unapproved_path(self):
        with self.assertRaises(CurationError):
            list(self.reader.chunks("../extracted/PARAM.SFO"))

    def test_zero_chunk(self):
        with self.assertRaises(ValueError):
            list(self.reader.chunks(self.name, 0))

    def test_change_between_passes(self):
        list(self.reader.chunks(self.name))
        (self.case.out / self.name).write_bytes(b"edit")
        with self.assertRaises(SourceIdentityError):
            list(self.reader.chunks(self.name))

    def test_change_during_read(self):
        chunks = self.reader.chunks(self.name, 1)
        next(chunks)
        (self.case.out / self.name).write_bytes(b"modified")
        with self.assertRaises((CurationError, SourceIdentityError)):
            list(chunks)

    def test_extra_file_after_start(self):
        (self.case.out / "extra").touch()
        with self.assertRaises(CurationError):
            self.reader.revalidate()
