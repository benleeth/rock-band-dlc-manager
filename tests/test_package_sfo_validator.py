import pytest
from fixtures.sfo import build_sfo

from rbmanager.parsers.sfo import SfoParser
from rbmanager.services.package_sfo_validator import PackageSfoValidator


@pytest.fixture
def fields():
    return {
        "CATEGORY": "GD",
        "PARENTAL_LEVEL": 5,
        "PS3_SYSTEM_VER": "01.9200",
        "TITLE": "Rock Band",
        "TITLE_ID": "BLUS30050",
        "VERSION": "01.00",
    }


@pytest.fixture
def validator():
    return PackageSfoValidator()


def validate_fields(validator, fields):
    document = SfoParser().parse(build_sfo(fields))
    return validator.validate(document)


@pytest.mark.parametrize(
    "title_id",
    ["BLUS30050", "BLUS30282", "BLUS30463"],
)
def test_accept_supported_title_id(validator, fields, title_id):
    fields["TITLE_ID"] = title_id

    result = validate_fields(validator, fields)

    assert result.is_valid


@pytest.mark.parametrize(
    "key",
    [
        "CATEGORY",
        "PARENTAL_LEVEL",
        "PS3_SYSTEM_VER",
        "TITLE",
        "TITLE_ID",
        "VERSION",
    ],
)
def test_reject_missing_required_field(validator, fields, key):
    del fields[key]

    result = validate_fields(validator, fields)

    assert not result.is_valid
    assert result.errors[0].code == "missing_sfo_field"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("CATEGORY", 1),
        ("PARENTAL_LEVEL", "5"),
        ("PS3_SYSTEM_VER", 1),
        ("TITLE", 1),
        ("TITLE_ID", 1),
        ("VERSION", 1),
    ],
)
def test_reject_invalid_field_type(validator, fields, key, value):
    fields[key] = value

    result = validate_fields(validator, fields)

    assert not result.is_valid
    assert result.errors[0].code == "invalid_sfo_field_type"


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("TITLE_ID", "BLUS99999", "unsupported_title_id"),
        ("CATEGORY", "HG", "unsupported_sfo_category"),
        ("TITLE", "", "empty_sfo_title"),
        ("TITLE", "   ", "empty_sfo_title"),
        ("PARENTAL_LEVEL", 12, "invalid_parental_level"),
        ("PS3_SYSTEM_VER", "invalid", "invalid_system_version"),
        ("VERSION", "invalid", "invalid_sfo_version_field"),
    ],
)
def test_reject_invalid_metadata(validator, fields, key, value, code):
    fields[key] = value

    result = validate_fields(validator, fields)

    assert not result.is_valid
    assert result.errors[0].code == code


def test_accept_additional_fields(validator, fields):
    fields["EXTRA_FIELD"] = "Additional metadata"

    result = validate_fields(validator, fields)

    assert result.is_valid
