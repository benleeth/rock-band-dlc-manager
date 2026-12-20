import io
import runpy
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
verifier = runpy.run_path(str(ROOT / "scripts/verify_distribution.py"))
verify_distribution = verifier["verify_distribution"]
DistributionError = verifier["DistributionError"]
DIST_INFO = "rock_band_dlc_manager-0.1.0.dist-info"
SDIST_ROOT = "rock_band_dlc_manager-0.1.0"
VENDOR = "rbmanager/vendor/pykg"
METADATA = (
    b"Metadata-Version: 2.4\n"
    b"Name: rock-band-dlc-manager\n"
    b"Version: 0.1.0\n"
    b"License-Expression: MIT\n"
    b"License-File: LICENSE\n"
    b"License-File: src/rbmanager/vendor/pykg/LICENSE\n"
)


def wheel_members():
    return {
        f"{DIST_INFO}/METADATA": METADATA,
        f"{DIST_INFO}/licenses/LICENSE": (ROOT / "LICENSE").read_bytes(),
        f"{DIST_INFO}/licenses/src/{VENDOR}/LICENSE": (ROOT / f"src/{VENDOR}/LICENSE").read_bytes(),
        f"{VENDOR}/LICENSE": (ROOT / f"src/{VENDOR}/LICENSE").read_bytes(),
        f"{VENDOR}/README.md": (ROOT / f"src/{VENDOR}/README.md").read_bytes(),
        f"{VENDOR}/engine.py": b"# fixture",
    }


def sdist_members():
    return {
        f"{SDIST_ROOT}/PKG-INFO": METADATA,
        f"{SDIST_ROOT}/LICENSE": (ROOT / "LICENSE").read_bytes(),
        f"{SDIST_ROOT}/src/{VENDOR}/LICENSE": (ROOT / f"src/{VENDOR}/LICENSE").read_bytes(),
        f"{SDIST_ROOT}/src/{VENDOR}/README.md": (ROOT / f"src/{VENDOR}/README.md").read_bytes(),
        f"{SDIST_ROOT}/src/{VENDOR}/engine.py": b"# fixture",
    }


class TestDistributionLicenses(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def wheel(self, members):
        path = self.directory / "test.whl"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        return path

    def sdist(self, members):
        path = self.directory / "test.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for name, data in members.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        return path

    def test_valid_wheel(self):
        verify_distribution(self.wheel(wheel_members()))

    def test_valid_sdist(self):
        verify_distribution(self.sdist(sdist_members()))

    def test_wheel_missing_project_license(self):
        members = wheel_members()
        del members[f"{DIST_INFO}/licenses/LICENSE"]
        with self.assertRaisesRegex(DistributionError, "Missing required file"):
            verify_distribution(self.wheel(members))

    def test_wheel_missing_vendored_metadata_license(self):
        members = wheel_members()
        del members[f"{DIST_INFO}/licenses/src/{VENDOR}/LICENSE"]
        with self.assertRaisesRegex(DistributionError, "Missing required file"):
            verify_distribution(self.wheel(members))

    def test_wheel_missing_license_beside_vendored_code(self):
        members = wheel_members()
        del members[f"{VENDOR}/LICENSE"]
        with self.assertRaisesRegex(DistributionError, "Missing required file"):
            verify_distribution(self.wheel(members))

    def test_sdist_missing_vendor_license(self):
        members = sdist_members()
        del members[f"{SDIST_ROOT}/src/{VENDOR}/LICENSE"]
        with self.assertRaisesRegex(DistributionError, "Missing required file"):
            verify_distribution(self.sdist(members))

    def test_modified_vendor_license_rejected(self):
        members = wheel_members()
        members[f"{VENDOR}/LICENSE"] = b"incorrect copyright"
        with self.assertRaisesRegex(DistributionError, "Content differs"):
            verify_distribution(self.wheel(members))

    def test_metadata_must_declare_both_licenses(self):
        members = wheel_members()
        members[f"{DIST_INFO}/METADATA"] = METADATA.replace(
            b"License-File: src/rbmanager/vendor/pykg/LICENSE\n", b""
        )
        with self.assertRaisesRegex(DistributionError, "omits an original License-File"):
            verify_distribution(self.wheel(members))

    def test_missing_vendor_attribution(self):
        members = wheel_members()
        del members[f"{VENDOR}/README.md"]
        with self.assertRaisesRegex(DistributionError, "Missing required file"):
            verify_distribution(self.wheel(members))

    def test_legacy_wheel_module_rejected(self):
        members = wheel_members()
        members["rbmanager/services/pkglens.py"] = b"# stale"
        with self.assertRaisesRegex(DistributionError, "Legacy package integration"):
            verify_distribution(self.wheel(members))

    def test_legacy_sdist_model_and_test_rejected(self):
        for name in ("src/rbmanager/models/package.py", "tests/test_pkglens.py"):
            with self.subTest(name=name):
                members = sdist_members()
                members[f"{SDIST_ROOT}/{name}"] = b"# stale"
                with self.assertRaisesRegex(DistributionError, "Legacy package integration"):
                    verify_distribution(self.sdist(members))

    def test_unsupported_archive_format(self):
        with self.assertRaisesRegex(DistributionError, "Expected a .whl or .tar.gz"):
            verify_distribution(self.directory / "test.zip")
