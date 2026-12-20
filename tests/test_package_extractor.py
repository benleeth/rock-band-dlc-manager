from contextlib import contextmanager
from pathlib import Path

import pytest
from fixtures.packages import DEFAULT_DTA_PAYLOAD, build_dlc_package

from rbmanager.models.validation_issue import ValidationIssue
from rbmanager.models.validation_result import ValidationResult
from rbmanager.services.package_extractor import ExtractionError, PackageExtractor
from rbmanager.services.package_payload_reader import PayloadReadError
from rbmanager.services.source_identity import SourceIdentityError
from rbmanager.services.workspace_manager import WorkspaceError, WorkspaceManager

SONGS_PATH = "USRDIR/TESTPACK/songs"
MOGG_PATH = f"{SONGS_PATH}/test/test.mogg"
EDAT_PATH = f"{SONGS_PATH}/test/test.mid.edat"
DTA_PATH = f"{SONGS_PATH}/songs.dta"

MOGG_PAYLOAD = b"\x0b\x00\x00\x00audio"
EDAT_PAYLOAD = b"NPD\x00midi"


@pytest.fixture
def manager(tmp_path):
    return WorkspaceManager(tmp_path / "workspace")


@pytest.fixture
def extractor(manager):
    return PackageExtractor(manager)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "test.pkg"
    path.write_bytes(build_dlc_package().getvalue())

    return path


def assert_workspace_empty(manager):
    if manager.root.exists():
        assert list(manager.root.iterdir()) == []


# Successful extraction


def test_extract_valid_package(extractor, source):
    result = extractor.extract(source)

    assert result.inspection.is_valid
    assert result.destination.is_dir()
    assert result.song_count == 1
    assert result.files_written == 6
    assert result.directories_created == 4
    assert result.bytes_written == 375


def test_extract_preserves_source(extractor, source):
    before = source.read_bytes()
    identity = extractor.identity_service.capture_path(source)

    result = extractor.extract(source)

    assert source.read_bytes() == before
    assert result.source_identity == identity

    extractor.identity_service.verify_path(source, identity)


def test_extract_preserves_source_path(extractor, source):
    result = extractor.extract(source)

    assert result.source == source.resolve()


def test_extract_preserves_mogg_payload(extractor, source):
    result = extractor.extract(source)

    assert (result.destination / MOGG_PATH).read_bytes() == MOGG_PAYLOAD


def test_extract_preserves_edat_payload(extractor, source):
    result = extractor.extract(source)

    assert (result.destination / EDAT_PATH).read_bytes() == EDAT_PAYLOAD


def test_extract_preserves_dta_payload(extractor, source):
    result = extractor.extract(source)

    assert (result.destination / DTA_PATH).read_bytes() == DEFAULT_DTA_PAYLOAD


def test_extract_preserves_root_files(extractor, source):
    result = extractor.extract(source)

    assert (result.destination / "ICON0.PNG").is_file()
    assert (result.destination / "PARAM.SFO").is_file()
    assert (result.destination / "PS3LOGO.DAT").is_file()


def test_extract_preserves_directory_structure(extractor, source):
    result = extractor.extract(source)

    directories = {
        path.relative_to(result.destination).as_posix()
        for path in result.destination.rglob("*")
        if path.is_dir()
    }

    assert directories == {
        "USRDIR",
        "USRDIR/TESTPACK",
        SONGS_PATH,
        f"{SONGS_PATH}/test",
    }


def test_extract_matches_validated_inventory(extractor, source):
    result = extractor.extract(source)

    expected = {item.name: item.data_size for item in result.inspection.items if item.is_file}

    actual = {
        path.relative_to(result.destination).as_posix(): path.stat().st_size
        for path in result.destination.rglob("*")
        if path.is_file()
    }

    assert actual == expected
    assert sum(actual.values()) == result.bytes_written


def test_extract_retains_workspace_ownership(
    extractor,
    manager,
    source,
):
    result = extractor.extract(source)

    assert manager.owns(result.workspace)
    assert result.workspace.root.is_dir()


def test_extract_does_not_create_later_stage_directories(
    extractor,
    source,
):
    result = extractor.extract(source)

    assert not result.workspace.curated.exists()
    assert not result.workspace.output.exists()


def test_repeated_extraction_uses_isolated_workspaces(
    extractor,
    source,
):
    first = extractor.extract(source)
    second = extractor.extract(source)

    assert first.workspace.root != second.workspace.root

    assert first.destination.is_dir()
    assert second.destination.is_dir()

    assert (first.destination / MOGG_PATH).read_bytes() == (
        second.destination / MOGG_PATH
    ).read_bytes()


def test_cleanup_preserves_other_extraction(
    extractor,
    manager,
    source,
):
    first = extractor.extract(source)
    second = extractor.extract(source)

    manager.cleanup(first.workspace)

    assert not first.workspace.root.exists()
    assert second.destination.is_dir()
    assert manager.owns(second.workspace)
    assert source.is_file()


# Source rejection


def test_reject_missing_source(
    extractor,
    manager,
    tmp_path,
):
    with pytest.raises(FileNotFoundError):
        extractor.extract(tmp_path / "missing.pkg")

    assert_workspace_empty(manager)


def test_reject_invalid_package(
    extractor,
    manager,
    tmp_path,
):
    source = tmp_path / "invalid.pkg"
    source.write_bytes(b"Not a valid package")

    with pytest.raises(
        ExtractionError,
        match="Package inspection failed",
    ):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_reject_empty_package(
    extractor,
    manager,
    tmp_path,
):
    source = tmp_path / "empty.pkg"
    source.touch()

    with pytest.raises(ExtractionError):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_reject_truncated_package(
    extractor,
    manager,
    source,
):
    source.write_bytes(source.read_bytes()[:512])

    with pytest.raises(ExtractionError):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_rejected_package_does_not_create_workspace(
    extractor,
    manager,
    tmp_path,
):
    source = tmp_path / "invalid.pkg"
    source.write_bytes(b"Invalid")

    with pytest.raises(ExtractionError):
        extractor.extract(source)

    assert not manager.root.exists()


# Source identity protection


def test_detect_source_change_during_inspection(
    extractor,
    manager,
    source,
    monkeypatch,
):
    original_inspect = extractor.inspector.inspect

    def inspect(stream):
        result = original_inspect(stream)

        with source.open("ab") as output:
            output.write(b"modified")

        return result

    monkeypatch.setattr(
        extractor.inspector,
        "inspect",
        inspect,
    )

    with pytest.raises(SourceIdentityError):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_detect_source_change_during_extraction(
    extractor,
    manager,
    source,
    monkeypatch,
):
    original_parallel_chunks = extractor.payload_reader.parallel_chunks
    modified = False

    @contextmanager
    def parallel_chunks(stream, header, item, **kwargs):
        nonlocal modified

        with original_parallel_chunks(stream, header, item, **kwargs) as chunks:
            yield chunks

        if not modified:
            with source.open("ab") as output:
                output.write(b"modified")

            modified = True

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        parallel_chunks,
    )

    with pytest.raises(SourceIdentityError):
        extractor.extract(source)

    assert modified
    assert_workspace_empty(manager)


def test_inspection_and_extraction_use_same_stream(
    extractor,
    source,
    monkeypatch,
):
    streams = []

    original_inspect = extractor.inspector.inspect
    original_parallel_chunks = extractor.payload_reader.parallel_chunks

    def inspect(stream):
        streams.append(stream)
        return original_inspect(stream)

    @contextmanager
    def parallel_chunks(stream, header, item, **kwargs):
        streams.append(stream)

        with original_parallel_chunks(stream, header, item, **kwargs) as chunks:
            yield chunks

    monkeypatch.setattr(
        extractor.inspector,
        "inspect",
        inspect,
    )

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        parallel_chunks,
    )

    extractor.extract(source)

    assert len(streams) > 1
    assert all(stream is streams[0] for stream in streams)
    assert streams[0].closed


# Extraction failure recovery


def test_cleanup_after_payload_read_failure(
    extractor,
    manager,
    source,
    monkeypatch,
):
    def fail(*args, **kwargs):
        raise PayloadReadError("Simulated payload failure")

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        fail,
    )

    with pytest.raises(
        PayloadReadError,
        match="Simulated payload failure",
    ):
        extractor.extract(source)

    assert_workspace_empty(manager)
    assert source.is_file()


def test_cleanup_after_partial_payload(
    extractor,
    manager,
    source,
    monkeypatch,
):
    @contextmanager
    def parallel_chunks(*args, **kwargs):
        def interrupted():
            yield b"partial"
            raise PayloadReadError("Interrupted payload")

        yield interrupted()

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        parallel_chunks,
    )

    with pytest.raises(
        PayloadReadError,
        match="Interrupted payload",
    ):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_cleanup_after_payload_size_mismatch(
    extractor,
    manager,
    source,
    monkeypatch,
):
    @contextmanager
    def parallel_chunks(*args, **kwargs):
        yield iter((b"x",))

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        parallel_chunks,
    )

    with pytest.raises(
        ExtractionError,
        match="Extracted size mismatch",
    ):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_cleanup_after_destination_write_failure(
    extractor,
    manager,
    source,
    monkeypatch,
):
    original_open = Path.open

    def open_path(path, mode="r", *args, **kwargs):
        if mode == "xb":
            raise PermissionError("Simulated write failure")

        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_path)

    with pytest.raises(
        PermissionError,
        match="Simulated write failure",
    ):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_cleanup_after_verification_failure(
    extractor,
    manager,
    source,
    monkeypatch,
):
    def validate(root, items):
        return ValidationResult(
            errors=(
                ValidationIssue(
                    code="simulated_verification_failure",
                    message="Simulated verification failure",
                    path="ICON0.PNG",
                ),
            )
        )

    monkeypatch.setattr(
        extractor.verifier,
        "validate",
        validate,
    )

    with pytest.raises(
        ExtractionError,
        match="Extraction verification failed",
    ):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_cleanup_after_actual_filesystem_discrepancy(
    extractor,
    manager,
    source,
    monkeypatch,
):
    original_validate = extractor.verifier.validate

    def validate(root, items):
        (root / "unexpected.txt").write_bytes(b"unexpected")

        return original_validate(root, items)

    monkeypatch.setattr(
        extractor.verifier,
        "validate",
        validate,
    )

    with pytest.raises(
        ExtractionError,
        match="unexpected_extracted_file",
    ):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_cleanup_after_interruption(
    extractor,
    manager,
    source,
    monkeypatch,
):
    def fail(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        fail,
    )

    with pytest.raises(KeyboardInterrupt):
        extractor.extract(source)

    assert_workspace_empty(manager)


def test_cleanup_failure_preserves_original_exception(
    extractor,
    manager,
    source,
    monkeypatch,
):
    def fail_payload(*args, **kwargs):
        raise PayloadReadError("Original extraction failure")

    def fail_cleanup(workspace):
        raise WorkspaceError("Simulated cleanup failure")

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        fail_payload,
    )

    monkeypatch.setattr(
        manager,
        "cleanup",
        fail_cleanup,
    )

    with pytest.raises(
        PayloadReadError,
        match="Original extraction failure",
    ) as caught:
        extractor.extract(source)

    notes = caught.value.__notes__

    assert any("Workspace cleanup failed" in note for note in notes)

    assert any("Remaining workspace" in note for note in notes)

    assert len(list(manager.root.iterdir())) == 1


def test_failed_extraction_preserves_existing_workspace(
    extractor,
    manager,
    source,
    monkeypatch,
):
    existing = extractor.extract(source)

    def fail(*args, **kwargs):
        raise PayloadReadError("Second extraction failed")

    monkeypatch.setattr(
        extractor.payload_reader,
        "parallel_chunks",
        fail,
    )

    with pytest.raises(PayloadReadError):
        extractor.extract(source)

    assert existing.destination.is_dir()
    assert manager.owns(existing.workspace)

    assert list(manager.root.iterdir()) == [
        existing.workspace.root,
    ]

    assert (existing.destination / MOGG_PATH).read_bytes() == MOGG_PAYLOAD
