"""Shared input types, so every module trims and limits text the same way."""

from typing import Annotated

from pydantic import StringConstraints


def text(maximum: int, minimum: int = 0) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=minimum, max_length=maximum)


Title = Annotated[str, text(200, 2)]
LongText = Annotated[str, text(5000)]
