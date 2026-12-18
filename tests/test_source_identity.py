import io
import os
from dataclasses import FrozenInstanceError, replace

import pytest

from rbmanager.models.source_identity import SourceIdentity
from rbmanager.services.source_identity import (
    SourceIdentityError,
    SourceIdentityService,
)


@pytest.fixture
def service():
    return SourceIdentityService()


@pytest.fixture
def package(tmp_path):
    path = tmp_path / "test.pkg"
    path.write_bytes(b"Test package contents")

    return path


def test_capture_source_identity(service, package):
    with package.open("rb") as stream:
        identity = service.capture(stream)

    assert isinstance(identity, SourceIdentity)
    assert identity.size == package.stat().st_size
    assert identity.device == package.stat().st_dev
    assert identity.inode == package.stat().st_ino
    assert identity.modified_ns == package.stat().st_mtime_ns
    assert identity.changed_ns == package.stat().st_ctime_ns


def test_capture_path_identity(service, package):
    identity = service.capture_path(package)

    assert isinstance(identity, SourceIdentity)
    assert identity.size == package.stat().st_size


def test_stream_and_path_identity_match(service, package):
    with package.open("rb") as stream:
        stream_identity = service.capture(stream)
        path_identity = service.capture_path(package)

    assert stream_identity == path_identity


def test_verify_unchanged_stream(service, package):
    with package.open("rb") as stream:
        identity = service.capture(stream)

        service.verify(stream, identity)


def test_verify_unchanged_path(service, package):
    identity = service.capture_path(package)

    service.verify_path(package, identity)


def test_capture_does_not_change_stream_position(
    service,
    package,
):
    with package.open("rb") as stream:
        stream.seek(5)

        service.capture(stream)

        assert stream.tell() == 5


def test_verify_does_not_change_stream_position(
    service,
    package,
):
    with package.open("rb") as stream:
        identity = service.capture(stream)

        stream.seek(5)

        service.verify(stream, identity)

        assert stream.tell() == 5


def test_capture_does_not_modify_source(service, package):
    original = package.read_bytes()
    before = package.stat()

    with package.open("rb") as stream:
        service.capture(stream)

    after = package.stat()

    assert package.read_bytes() == original
    assert before.st_size == after.st_size
    assert before.st_mtime_ns == after.st_mtime_ns
    assert before.st_ctime_ns == after.st_ctime_ns


def test_identity_is_immutable(service, package):
    identity = service.capture_path(package)

    with pytest.raises(FrozenInstanceError):
        identity.size = 0


def test_reject_in_memory_stream(service):
    stream = io.BytesIO(b"Test package")

    with pytest.raises(SourceIdentityError):
        service.capture(stream)


def test_reject_closed_stream(service, package):
    stream = package.open("rb")
    stream.close()

    with pytest.raises(SourceIdentityError):
        service.capture(stream)


def test_reject_missing_path(service, tmp_path):
    with pytest.raises(SourceIdentityError):
        service.capture_path(tmp_path / "missing.pkg")


def test_reject_directory_path(service, tmp_path):
    with pytest.raises(
        SourceIdentityError,
        match="regular file",
    ):
        service.capture_path(tmp_path)


def test_detect_source_growth(service, package):
    with package.open("rb") as stream:
        identity = service.capture(stream)

        with package.open("ab") as writer:
            writer.write(b"Additional contents")

        with pytest.raises(
            SourceIdentityError,
            match="changed since inspection",
        ):
            service.verify(stream, identity)


def test_detect_source_truncation(service, package):
    with package.open("rb") as stream:
        identity = service.capture(stream)

        with package.open("r+b") as writer:
            writer.truncate(1)

        with pytest.raises(SourceIdentityError):
            service.verify(stream, identity)


def test_detect_modified_timestamp(service, package):
    with package.open("rb") as stream:
        identity = service.capture(stream)
        info = package.stat()

        os.utime(
            package,
            ns=(
                info.st_atime_ns,
                info.st_mtime_ns + 2_000_000_000,
            ),
        )

        with pytest.raises(SourceIdentityError):
            service.verify(stream, identity)


def test_detect_same_size_content_change(service, package):
    with package.open("rb") as stream:
        identity = service.capture(stream)

        with package.open("r+b") as writer:
            writer.write(b"X")

        info = package.stat()

        os.utime(
            package,
            ns=(
                info.st_atime_ns,
                identity.modified_ns + 2_000_000_000,
            ),
        )

        assert package.stat().st_size == identity.size

        with pytest.raises(SourceIdentityError):
            service.verify(stream, identity)


def test_detect_replaced_source_path(
    service,
    package,
    tmp_path,
):
    identity = service.capture_path(package)

    replacement = tmp_path / "replacement.pkg"
    replacement.write_bytes(package.read_bytes())
    replacement.replace(package)

    with pytest.raises(
        SourceIdentityError,
        match="no longer matches",
    ):
        service.verify_path(package, identity)


def test_detect_deleted_source_path(service, package):
    identity = service.capture_path(package)

    package.unlink()

    with pytest.raises(SourceIdentityError):
        service.verify_path(package, identity)


def test_detect_modified_source_path(service, package):
    identity = service.capture_path(package)

    package.write_bytes(b"Different package contents")

    with pytest.raises(SourceIdentityError):
        service.verify_path(package, identity)


@pytest.mark.parametrize(
    "field",
    [
        "device",
        "inode",
        "size",
        "modified_ns",
        "changed_ns",
    ],
)
def test_verify_compares_every_identity_field(
    service,
    package,
    field,
):
    with package.open("rb") as stream:
        identity = service.capture(stream)

        modified = replace(
            identity,
            **{field: getattr(identity, field) + 1},
        )

        with pytest.raises(SourceIdentityError):
            service.verify(stream, modified)


@pytest.mark.parametrize(
    "field",
    [
        "device",
        "inode",
        "size",
        "modified_ns",
        "changed_ns",
    ],
)
def test_verify_path_compares_every_identity_field(
    service,
    package,
    field,
):
    identity = service.capture_path(package)

    modified = replace(
        identity,
        **{field: getattr(identity, field) + 1},
    )

    with pytest.raises(SourceIdentityError):
        service.verify_path(package, modified)
