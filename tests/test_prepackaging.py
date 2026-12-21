import unittest
from dataclasses import replace

import test_curation_verifier as fixtures

from rbmanager.services.curator import CurationError
from rbmanager.services.prepackaging import PrepackagingValidator
from rbmanager.services.source_identity import SourceIdentityError


class TestPrepackaging(unittest.TestCase):
    def setUp(self):
        case = fixtures.TestCurationVerifier()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.run_selection()
        self.case = case
        self.validator = PrepackagingValidator(case.service.manager)
        self.prepared = self.validator.prepare(case.result, case.plan)
        self.asset = case.out / case.asset

    def test_repeat_validation(self):
        self.assertEqual(len(self.prepared.files), 3)
        for _ in range(2):
            self.assertTrue(self.validator.validate(self.prepared).is_valid)

    def test_both_copies_modified(self):
        for root in (self.case.out, self.case.ws.extracted):
            (root / self.case.asset).write_bytes(b"edit")
        with self.assertRaisesRegex(CurationError, "since preparation"):
            self.validator.validate(self.prepared)

    def test_identical_replacement(self):
        other = self.asset.with_suffix(".tmp")
        other.write_bytes(self.asset.read_bytes())
        other.replace(self.asset)
        with self.assertRaisesRegex(CurationError, "since preparation"):
            self.validator.validate(self.prepared)

    def test_digest_checked(self):
        first, *rest = self.prepared.files
        changed = replace(self.prepared, files=(replace(first, sha256=b"bad"), *rest))
        with self.assertRaises(CurationError):
            self.validator.validate(changed)

    def test_unexpected_directory(self):
        (self.case.out / "new").mkdir()
        with self.assertRaises(CurationError):
            self.validator.validate(self.prepared)

    def test_missing_asset(self):
        self.asset.unlink()
        with self.assertRaises(CurationError):
            self.validator.validate(self.prepared)

    def test_modified_metadata(self):
        (self.case.out / self.case.dta).write_bytes(b"changed")
        with self.assertRaises(CurationError):
            self.validator.validate(self.prepared)

    def test_hard_link(self):
        self.asset.unlink()
        self.asset.hardlink_to(self.case.ws.extracted / self.case.asset)
        with self.assertRaisesRegex(CurationError, "Hard-linked"):
            self.validator.validate(self.prepared)

    def test_source_change(self):
        self.case.source.write_bytes(b"changed")
        with self.assertRaises(SourceIdentityError):
            self.validator.validate(self.prepared)

    def test_wrong_manager(self):
        from rbmanager.services.workspace_manager import WorkspaceManager

        validator = PrepackagingValidator(WorkspaceManager(self.case.ws.root.parent))
        with self.assertRaises(CurationError):
            validator.validate(self.prepared)
