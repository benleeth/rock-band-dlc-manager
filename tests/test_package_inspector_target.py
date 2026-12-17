import pytest
from fixtures.packages import build_dlc_package

from rbmanager.services.package_inspector import PackageInspector


@pytest.fixture
def inspector():
    return PackageInspector()


@pytest.mark.parametrize(
    "content_id",
    [
        b"UP0006-BLUS30050_00-O25211Women",
        b"UP0006-BLUS30050_00-O20233RadioRadio",
        b"UP0006-BLUS30050_00-O1916821stCenturyDigitalBoy",
    ],
)
def test_inspector_accepts_matching_target(
    inspector,
    content_id,
):
    stream = build_dlc_package(content_id=content_id)

    result = inspector.inspect(stream)

    assert result.is_valid
    assert result.header is not None
    assert result.sfo is not None
    assert result.sfo.title_id == "BLUS30050"


def test_inspector_rejects_mismatched_target(inspector):
    stream = build_dlc_package(
        content_id=b"UP8802-BLUS30463_00-TESTPACKAGE",
    )

    result = inspector.inspect(stream)

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.validation.errors[0].code == ("installation_target_mismatch")


@pytest.mark.parametrize(
    "content_id",
    [
        b"INVALID",
        b"UP0006-BLUS30050_00-TEST/FILE",
        b"UP0006-BLUS30050_00-TEST FILE",
    ],
)
def test_inspector_rejects_invalid_content_id(
    inspector,
    content_id,
):
    stream = build_dlc_package(content_id=content_id)

    result = inspector.inspect(stream)

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.validation.errors[0].code == "invalid_content_id"


def test_inspector_rejects_empty_content_id(inspector):
    stream = build_dlc_package(content_id=b"")

    result = inspector.inspect(stream)

    assert not result.is_valid
    assert result.items == ()
    assert result.header is None
    assert result.sfo is None
    assert result.validation.errors[0].code == ("invalid_content_id_length")


def test_target_validation_skipped_after_sfo_failure(
    inspector,
    monkeypatch,
):
    def fail_if_called(*args, **kwargs):
        pytest.fail("Target validation should not execute.")

    monkeypatch.setattr(
        inspector.target_validator,
        "validate",
        fail_if_called,
    )

    monkeypatch.setattr(
        inspector.sfo_parser,
        "MAX_FILE_SIZE",
        4,
    )

    result = inspector.inspect(build_dlc_package())

    assert not result.is_valid
    assert result.validation.errors[0].code == "sfo_too_large"
