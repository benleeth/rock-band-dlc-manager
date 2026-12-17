import pytest
from fixtures.sfo import build_sfo

from rbmanager.parsers.sfo import SfoParser
from rbmanager.services.package_target_validator import PackageTargetValidator


@pytest.fixture
def validator():
    return PackageTargetValidator()


def make_sfo(title_id="BLUS30050"):
    return SfoParser().parse(build_sfo({"TITLE_ID": title_id}))


@pytest.mark.parametrize(
    ("content_id", "title_id"),
    [
        (
            "UP0006-BLUS30050_00-O25211Women",
            "BLUS30050",
        ),
        (
            "UP0006-BLUS30050_00-O20233RadioRadio",
            "BLUS30050",
        ),
        (
            "UP0006-BLUS30050_00-O1916821stCenturyDigitalBoy",
            "BLUS30050",
        ),
        (
            "UP8802-BLUS30463_00-O700145GiveItAway",
            "BLUS30463",
        ),
    ],
)
def test_accept_matching_target(validator, content_id, title_id):
    result = validator.validate(
        content_id,
        make_sfo(title_id),
    )

    assert result.is_valid


@pytest.mark.parametrize(
    ("content_id", "title_id"),
    [
        (
            "UP0006-BLUS30050_00-TEST",
            "BLUS30463",
        ),
        (
            "UP8802-BLUS30463_00-TEST",
            "BLUS30050",
        ),
    ],
)
def test_reject_mismatched_target(validator, content_id, title_id):
    result = validator.validate(
        content_id,
        make_sfo(title_id),
    )

    assert not result.is_valid
    assert result.errors[0].code == "installation_target_mismatch"


@pytest.mark.parametrize(
    "content_id",
    [
        "INVALID",
        "UP0006-BLUS30050",
        "UP0006-BLUS30050_00-",
        "UP0006-BLUS30050_00-TEST/FILE",
        "UP0006-BLUS30050_00-TEST\\FILE",
        "UP0006-BLUS30050_00-TEST FILE",
        "UP0006-BLUS30050_00-TEST\x00",
        "UP0006-BLUS30050_00-TEST\n",
        "UP0006-BLUS30050_00-TESTé",
        "UP0006-BLUS30050_XX-TEST",
        "UP0006-blus30050_00-TEST",
    ],
)
def test_reject_invalid_content_id(validator, content_id):
    result = validator.validate(
        content_id,
        make_sfo(),
    )

    assert not result.is_valid
    assert result.errors[0].code == "invalid_content_id"


@pytest.mark.parametrize(
    "content_id",
    [
        "",
        "UP0006-BLUS30050_00-" + ("A" * 29),
    ],
)
def test_reject_invalid_content_id_length(validator, content_id):
    result = validator.validate(
        content_id,
        make_sfo(),
    )

    assert not result.is_valid
    assert result.errors[0].code == "invalid_content_id_length"


def test_accept_maximum_content_id_length(validator):
    prefix = "UP0006-BLUS30050_00-"
    content_id = prefix + ("A" * (48 - len(prefix)))

    assert len(content_id) == 48

    result = validator.validate(
        content_id,
        make_sfo(),
    )

    assert result.is_valid
