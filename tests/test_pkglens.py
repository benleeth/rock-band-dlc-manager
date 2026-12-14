import json
import subprocess
from unittest.mock import patch

import pytest

from rbmanager.services.pkglens import PkgLens, PkgLensError


@pytest.fixture
def pkglens():
    with patch(
        "rbmanager.services.pkglens.shutil.which",
        return_value="/usr/local/bin/pkglens",
    ):
        return PkgLens()


@pytest.fixture
def package_metadata():
    return {
        "contentId": {
            "raw": "UP0000-BLUS00000_00-TESTPACKAGE00000",
            "titleId": "BLUS00000",
        },
        "platform": "Ps3",
        "finalization": "Debug",
        "totalSize": 1000000,
        "metadata": {
            "contentType": "GameExec",
            "drmType": 3,
            "installDirectory": None,
        },
        "fileCount": 10,
        "directoryCount": 3,
        "sfo": {
            "title": "Test Package",
        },
    }


@pytest.fixture
def package_file(tmp_path):
    path = tmp_path / "test.pkg"
    path.touch()

    return path


@pytest.fixture
def package(pkglens, package_file, package_metadata):
    with patch("rbmanager.services.pkglens.subprocess.run") as mock_run:
        mock_run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps(package_metadata),
            stderr="",
        )

        return pkglens.info(package_file)


def test_missing_executable():
    with (
        patch(
            "rbmanager.services.pkglens.shutil.which",
            return_value=None,
        ),
        pytest.raises(PkgLensError, match="executable not found"),
    ):
        PkgLens()


def test_successful_command(pkglens):
    with patch("rbmanager.services.pkglens.subprocess.run") as mock_run:
        mock_run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="Success",
            stderr="",
        )

        assert pkglens.run("info", "test.pkg") == "Success"

        mock_run.assert_called_once_with(
            [
                str(pkglens.executable),
                "info",
                "test.pkg",
            ],
            capture_output=True,
            text=True,
            check=False,
        )


def test_failed_command(pkglens):
    with patch("rbmanager.services.pkglens.subprocess.run") as mock_run:
        mock_run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=4,
            stdout="",
            stderr="Integrity check failed",
        )

        with pytest.raises(
            PkgLensError,
            match="exited with code 4",
        ):
            pkglens.run("verify", "test.pkg")


def test_package_metadata(package):
    assert package.title == "Test Package"
    assert package.title_id == "BLUS00000"
    assert package.file_count == 10
    assert package.directory_count == 3
    assert package.total_size == 1000000
    assert package.drm_type == 3
    assert package.is_debug


def test_missing_package(pkglens, tmp_path):
    with pytest.raises(FileNotFoundError):
        pkglens.info(tmp_path / "missing.pkg")


def test_invalid_json(pkglens, package_file):
    with (
        patch.object(
            pkglens,
            "run",
            return_value="Invalid JSON",
        ),
        pytest.raises(
            PkgLensError,
            match="Invalid or unsupported package metadata",
        ),
    ):
        pkglens.info(package_file)


def test_extract_package(pkglens, package_file, tmp_path):
    destination = tmp_path / "extracted"

    def mock_extract(*args):
        destination.mkdir()
        return "Extraction complete"

    with patch.object(
        pkglens,
        "run",
        side_effect=mock_extract,
    ) as mock_run:
        result = pkglens.extract(package_file, destination)

        assert result == destination
        assert destination.is_dir()

        mock_run.assert_called_once_with(
            "extract",
            str(package_file),
            "--out",
            str(destination),
        )


def test_extract_existing_destination(
    pkglens,
    package_file,
    tmp_path,
):
    destination = tmp_path / "extracted"
    destination.mkdir()

    with pytest.raises(FileExistsError):
        pkglens.extract(package_file, destination)


def test_extract_missing_output(
    pkglens,
    package_file,
    tmp_path,
):
    with (
        patch.object(pkglens, "run", return_value=""),
        pytest.raises(
            PkgLensError,
            match="Extraction directory was not created",
        ),
    ):
        pkglens.extract(
            package_file,
            tmp_path / "extracted",
        )


def test_pack_package(pkglens, package, tmp_path):
    source = tmp_path / "extracted"
    source.mkdir()

    destination = tmp_path / "rebuilt.pkg"

    def mock_pack(*args):
        destination.touch()
        return "Packing complete"

    with patch.object(
        pkglens,
        "run",
        side_effect=mock_pack,
    ) as mock_run:
        result = pkglens.pack(
            source,
            destination,
            package,
        )

        assert result == destination
        assert destination.is_file()

        mock_run.assert_called_once_with(
            "pack",
            str(source),
            "--out",
            str(destination),
            "--content-id",
            package.content_id,
            "--content-type",
            package.content_type,
            "--drm-type",
            str(package.drm_type),
            "--debug",
        )


def test_pack_existing_destination(
    pkglens,
    package,
    tmp_path,
):
    source = tmp_path / "extracted"
    source.mkdir()

    destination = tmp_path / "rebuilt.pkg"
    destination.touch()

    with pytest.raises(FileExistsError):
        pkglens.pack(source, destination, package)


def test_pack_missing_source(pkglens, package, tmp_path):
    with pytest.raises(NotADirectoryError):
        pkglens.pack(
            tmp_path / "missing",
            tmp_path / "rebuilt.pkg",
            package,
        )


def test_verify_package(pkglens, package_file):
    with patch.object(
        pkglens,
        "run",
        return_value="Integrity: OK",
    ) as mock_run:
        assert pkglens.verify(package_file) == "Integrity: OK"

        mock_run.assert_called_once_with(
            "verify",
            str(package_file),
        )


def test_verify_missing_package(pkglens, tmp_path):
    with pytest.raises(FileNotFoundError):
        pkglens.verify(tmp_path / "missing.pkg")
