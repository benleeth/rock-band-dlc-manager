from pathlib import Path

import pytest

from rbmanager.models.package_item import PackageItem
from rbmanager.services.extraction_verifier import ExtractionVerifier


@pytest.fixture
def verifier():
    return ExtractionVerifier()


@pytest.fixture
def items():
    return (
        PackageItem(
            name="USRDIR",
            data_offset=0,
            data_size=0,
            flags=0x80000004,
        ),
        PackageItem(
            name="USRDIR/TESTPACK/songs/test/test.mogg",
            data_offset=0,
            data_size=5,
            flags=0x80000003,
        ),
        PackageItem(
            name="USRDIR/TESTPACK/songs/test/test.pan",
            data_offset=0,
            data_size=0,
            flags=0x80000003,
        ),
    )


@pytest.fixture
def extracted(tmp_path):
    root = tmp_path / "extracted"
    directory = root / "USRDIR/TESTPACK/songs/test"

    directory.mkdir(parents=True)

    (directory / "test.mogg").write_bytes(b"audio")
    (directory / "test.pan").write_bytes(b"")

    return root


def error_codes(result):
    return {error.code for error in result.errors}


def create_symlink(
    link: Path,
    target: Path,
    *,
    directory: bool = False,
):
    try:
        link.symlink_to(
            target,
            target_is_directory=directory,
        )
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symbolic links unavailable: {exc}")


def test_accept_valid_extraction(verifier, extracted, items):
    result = verifier.validate(extracted, items)

    assert result.is_valid
    assert result.error_count == 0
    assert result.warning_count == 0


def test_accept_implicit_directories(verifier, extracted, items):
    result = verifier.validate(extracted, items[1:])

    assert result.is_valid


def test_accept_empty_file(verifier, extracted, items):
    path = extracted / items[2].name

    assert path.is_file()
    assert path.stat().st_size == 0
    assert verifier.validate(extracted, items).is_valid


def test_accept_empty_directory(verifier, extracted, items):
    directory = extracted / "USRDIR/empty"
    directory.mkdir()

    extra_item = PackageItem(
        name="USRDIR/empty",
        data_offset=0,
        data_size=0,
        flags=0x80000004,
    )

    result = verifier.validate(
        extracted,
        (*items, extra_item),
    )

    assert result.is_valid


def test_reject_missing_root(verifier, tmp_path, items):
    result = verifier.validate(
        tmp_path / "missing",
        items,
    )

    assert not result.is_valid
    assert "invalid_extraction_root" in error_codes(result)


def test_reject_root_that_is_file(verifier, tmp_path, items):
    root = tmp_path / "extracted"
    root.write_bytes(b"file")

    result = verifier.validate(root, items)

    assert not result.is_valid
    assert "invalid_extraction_root" in error_codes(result)


def test_reject_missing_file(verifier, extracted, items):
    (extracted / items[1].name).unlink()

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "missing_extracted_file" in error_codes(result)


def test_reject_missing_empty_file(verifier, extracted, items):
    (extracted / items[2].name).unlink()

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "missing_extracted_file" in error_codes(result)


def test_reject_unexpected_file(verifier, extracted, items):
    (extracted / "unexpected.txt").write_bytes(b"unexpected")

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "unexpected_extracted_file" in error_codes(result)


@pytest.mark.parametrize(
    "payload",
    [b"", b"aud", b"audio-extra"],
)
def test_reject_incorrect_file_size(
    verifier,
    extracted,
    items,
    payload,
):
    (extracted / items[1].name).write_bytes(payload)

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "extracted_file_size_mismatch" in error_codes(result)


def test_reject_nonempty_marker(verifier, extracted, items):
    (extracted / items[2].name).write_bytes(b"unexpected")

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "extracted_file_size_mismatch" in error_codes(result)


def test_reject_missing_directory(verifier, extracted, items):
    (extracted / items[1].name).unlink()
    (extracted / items[2].name).unlink()

    (extracted / items[1].name).parent.rmdir()

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "missing_extracted_directory" in error_codes(result)
    assert "missing_extracted_file" in error_codes(result)


def test_reject_unexpected_directory(verifier, extracted, items):
    (extracted / "unexpected").mkdir()

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "unexpected_extracted_directory" in error_codes(result)


def test_reject_directory_replacing_file(
    verifier,
    extracted,
    items,
):
    path = extracted / items[1].name

    path.unlink()
    path.mkdir()

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "missing_extracted_file" in error_codes(result)
    assert "unexpected_extracted_directory" in error_codes(result)


def test_reject_file_replacing_directory(
    verifier,
    extracted,
    items,
):
    (extracted / items[1].name).unlink()
    (extracted / items[2].name).unlink()

    directory = (extracted / items[1].name).parent

    directory.rmdir()
    directory.write_bytes(b"file")

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "missing_extracted_directory" in error_codes(result)
    assert "unexpected_extracted_file" in error_codes(result)


def test_reject_filename_case_mismatch(
    verifier,
    extracted,
    items,
):
    original = extracted / items[1].name
    temporary = original.with_name("temporary.mogg")
    renamed = original.with_name("TEST.MOGG")

    # Use an intermediate name for case-insensitive filesystems.
    original.rename(temporary)
    temporary.rename(renamed)

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "missing_extracted_file" in error_codes(result)
    assert "unexpected_extracted_file" in error_codes(result)


def test_reject_symlink_root(
    verifier,
    extracted,
    items,
    tmp_path,
):
    link = tmp_path / "linked-extraction"

    create_symlink(link, extracted, directory=True)

    result = verifier.validate(link, items)

    assert not result.is_valid
    assert "invalid_extraction_root" in error_codes(result)


def test_reject_file_symlink(
    verifier,
    extracted,
    items,
    tmp_path,
):
    external = tmp_path / "external.mogg"
    external.write_bytes(b"audio")

    path = extracted / items[1].name
    path.unlink()

    create_symlink(path, external)

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "redirected_extracted_path" in error_codes(result)
    assert external.read_bytes() == b"audio"


def test_reject_directory_symlink(
    verifier,
    extracted,
    items,
    tmp_path,
):
    external = tmp_path / "external"
    external.mkdir()

    protected = external / "protected.txt"
    protected.write_bytes(b"protected")

    link = extracted / "external-link"

    create_symlink(link, external, directory=True)

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "redirected_extracted_path" in error_codes(result)

    assert not any(error.path == "external-link/protected.txt" for error in result.errors)

    assert protected.read_bytes() == b"protected"


def test_reject_dangling_symlink(
    verifier,
    extracted,
    items,
    tmp_path,
):
    link = extracted / "dangling-link"

    create_symlink(link, tmp_path / "missing")

    result = verifier.validate(extracted, items)

    assert not result.is_valid
    assert "redirected_extracted_path" in error_codes(result)


def test_report_multiple_errors(verifier, extracted, items):
    (extracted / items[1].name).unlink()
    (extracted / items[2].name).write_bytes(b"unexpected")
    (extracted / "extra.txt").write_bytes(b"extra")
    (extracted / "extra-directory").mkdir()

    result = verifier.validate(extracted, items)

    assert not result.is_valid

    assert error_codes(result) == {
        "missing_extracted_file",
        "extracted_file_size_mismatch",
        "unexpected_extracted_file",
        "unexpected_extracted_directory",
    }

    assert result.error_count == 4


def test_verification_does_not_modify_files(
    verifier,
    extracted,
    items,
):
    path = extracted / items[1].name

    before = path.stat()
    contents = path.read_bytes()

    result = verifier.validate(extracted, items)

    after = path.stat()

    assert result.is_valid
    assert path.read_bytes() == contents
    assert before.st_size == after.st_size
    assert before.st_mtime_ns == after.st_mtime_ns
    assert before.st_ctime_ns == after.st_ctime_ns
