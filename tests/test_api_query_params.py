"""Tests for the shared query-parameter parsing helpers."""

from enum import Enum, StrEnum

import pytest
from fastapi import HTTPException

from jidou.api.query_params import parse_enum_query


class _Color(StrEnum):
    RED = "red"
    BLUE = "blue"


class _Plain(Enum):
    ONE = "one"


def test_none_means_no_filter() -> None:
    """An absent parameter is not an error and yields no filter."""
    assert parse_enum_query(None, _Color, "color") is None


def test_valid_value_returns_the_member() -> None:
    """A valid value is returned as the enum member."""
    assert parse_enum_query("red", _Color, "color") is _Color.RED
    assert parse_enum_query("one", _Plain, "kind") is _Plain.ONE


def test_invalid_value_is_a_400_listing_the_valid_values() -> None:
    """An unknown value is rejected with the same message shape the routes always used."""
    with pytest.raises(HTTPException) as exc:
        parse_enum_query("green", _Color, "status")

    assert exc.value.status_code == 400
    assert exc.value.detail == "Invalid status 'green'. Must be one of: ['red', 'blue']"


def test_the_parameter_name_appears_in_the_message() -> None:
    """The name argument labels the error so callers can reuse the helper for any parameter."""
    with pytest.raises(HTTPException) as exc:
        parse_enum_query("x", _Color, "color")

    assert exc.value.detail.startswith("Invalid color 'x'.")


@pytest.mark.parametrize("value", ["", "RED", " red", "red "])
def test_matching_is_exact(value: str) -> None:
    """Empty, differently-cased or padded values are invalid, not coerced."""
    with pytest.raises(HTTPException) as exc:
        parse_enum_query(value, _Color, "color")

    assert exc.value.status_code == 400
