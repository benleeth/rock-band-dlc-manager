import hashlib
import unittest
from concurrent.futures import CancelledError
from threading import Event
from unittest.mock import Mock, patch

import test_curation_verifier as fixtures

from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.repack_output import RepackOutput, RepackOutputError
from rbmanager.services.source_identity import SourceIdentityError
from rbmanager.services.workspace_manager import WorkspaceManager

BODY = b"test fixture" * 100
DATA = BODY + hashlib.sha1(BODY, usedforsecurity=False).digest() + bytes(12)


class TestRepackOutput(unittest.TestCase):
    def setUp(self):
        case = fixtures.TestCurationVerifier()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.result = case.result
        self.service = RepackOutput(case.service.manager)
        self.directory = case.ws.output
        self.target = self.directory / "curated.pkg"
        self.cancel = Event()
        self.verify = Mock(return_value=ValidationResult())

    def publish(self, writer=None):
        return self.service.publish(
            self.result,
            writer or (lambda path: path.write_bytes(DATA)),
            self.verify,
            cancel=self.cancel,
        )

    def assert_clean(self):
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assertEqual(self.result.source.read_bytes(), b"fixture")

    def test_publish(self):
        def inspect(path):
            self.assertFalse(self.target.exists())
            self.assertEqual(path.read_bytes(), DATA)
            return ValidationResult()

        self.verify.side_effect = inspect
        self.assertEqual(self.publish(), self.target)
        self.assertEqual(self.target.read_bytes(), DATA)
        self.assertEqual(list(self.directory.iterdir()), [self.target])
        self.assertEqual(self.result.source.read_bytes(), b"fixture")

    def test_existing(self):
        self.directory.mkdir()
        self.target.write_bytes(b"existing")
        writer = Mock()
        with self.assertRaises(FileExistsError):
            self.publish(writer)
        writer.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b"existing")

    def test_racing_destination(self):
        def inspect(path):
            self.target.write_bytes(b"winner")
            return ValidationResult()

        self.verify.side_effect = inspect
        with self.assertRaises(FileExistsError):
            self.publish()
        self.assertEqual(self.target.read_bytes(), b"winner")
        self.assertEqual(list(self.directory.iterdir()), [self.target])

    def test_invalid_digest(self):
        for data in (b"", bytes(32), BODY + bytes(32), b"x" + DATA):
            with self.subTest(length=len(data)), self.assertRaises(RepackOutputError):
                self.publish(lambda path, data=data: path.write_bytes(data))
            self.assert_clean()
        self.verify.assert_not_called()

    def test_failed_validation(self):
        self.verify.return_value = ValidationResult(errors=(ValidationIssue("bad", "bad"),))
        with self.assertRaises(RepackOutputError):
            self.publish()
        self.assert_clean()

    def test_verifier_exception(self):
        self.verify.side_effect = RuntimeError("failed")
        with self.assertRaises(RuntimeError):
            self.publish()
        self.assert_clean()

    def test_partial_write(self):
        def fail(path):
            path.write_bytes(b"partial")
            path.with_suffix(".tmp").touch()
            raise OSError("disk full")

        with self.assertRaises(OSError):
            self.publish(fail)
        self.assert_clean()

    def test_cancel_before_write(self):
        self.cancel.set()
        writer = Mock()
        with self.assertRaises(CancelledError):
            self.publish(writer)
        writer.assert_not_called()

    def test_cancel_after_verification(self):
        def inspect(path):
            self.cancel.set()
            return ValidationResult()

        self.verify.side_effect = inspect
        with self.assertRaises(CancelledError):
            self.publish()
        self.assert_clean()

    def test_changed_after_digest(self):
        def inspect(path):
            path.write_bytes(b"replacement")
            return ValidationResult()

        self.verify.side_effect = inspect
        with self.assertRaises(SourceIdentityError):
            self.publish()
        self.assert_clean()

    def test_source_alias(self):
        with self.assertRaises((RepackOutputError, SourceIdentityError)):
            self.publish(lambda path: path.hardlink_to(self.result.source))
        self.assert_clean()

    def test_redirected_directory(self):
        try:
            self.directory.symlink_to(self.result.destination, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaises(RepackOutputError):
            self.publish()
        self.assertFalse(self.target.exists())

    def test_unknown_workspace(self):
        self.service = RepackOutput(WorkspaceManager(self.directory.parent.parent))
        with self.assertRaises(RepackOutputError):
            self.publish()

    def test_link_failure(self):
        with patch("os.link", side_effect=OSError("unsupported")), self.assertRaises(OSError):
            self.publish()
        self.assert_clean()
