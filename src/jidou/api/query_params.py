"""Parsing helpers for route query parameters.

These replace the hand-written ``try: Enum(value) / except ValueError: raise 400``
blocks that were repeated across route modules, so every endpoint rejects an
unknown value with the same message.
"""

from enum import Enum

from fastapi import HTTPException


def parse_enum_query[E: Enum](value: str | None, enum_cls: type[E], name: str) -> E | None:
    """Validate an optional enum-valued query parameter.

    Matching is exact: the value must equal a member's value, so empty strings and
    differently-cased or padded values are invalid rather than coerced.

    Args:
        value: Raw query value, or ``None`` when the parameter was not sent.
        enum_cls: The enum whose member values are the valid choices.
        name: The parameter name, used in the error message (for example ``"status"``).

    Returns:
        The matching enum member, or ``None`` when no value was given.

    Raises:
        HTTPException: 400 listing the valid values when *value* is not one of them.
    """
    if value is None:
        return None
    try:
        return enum_cls(value)
    except ValueError:
        valid = [member.value for member in enum_cls]
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {name} {value!r}. Must be one of: {valid}",
        ) from None
