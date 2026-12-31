"""What a record can hold. Every value is checked here, whoever wrote it."""

import math
import re
from datetime import date
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, StringConstraints, model_validator
from pydantic import Field as Limits

from imboni.core.errors import AppError
from imboni.core.fields import text

Kind = Literal["text", "number", "date", "choice"]
_LONGEST_VALUE = 2000


class Field(BaseModel):
    # Stays when the field is renamed, so that saved records keep their values.
    key: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    name: Annotated[str, text(60, 1)]
    kind: Kind = "text"
    required: bool = False
    options: Annotated[list[Annotated[str, text(60, 1)]], Limits(max_length=20)] = []

    @model_validator(mode="after")
    def _whole(self) -> Self:
        if self.kind == "choice" and len(set(self.options)) < 2:
            raise ValueError("Give a choice at least two options")
        self.options = list(dict.fromkeys(self.options)) if self.kind == "choice" else []
        return self

    @staticmethod
    def key_of(name: str) -> str:
        return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]


def _checked(field: Field, value: Any) -> str | float:
    problem = AppError(422, "invalid_value", f"“{field.name}” isn't filled in correctly.")
    if field.kind == "number":
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise problem from exc
        if not math.isfinite(number) or abs(number) >= 1e15 or isinstance(value, bool):
            raise problem
        return number
    if not isinstance(value, str) or len(value) > _LONGEST_VALUE or "\x00" in value:
        raise problem
    if field.kind == "date":
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError as exc:
            message = f"“{field.name}” needs a date such as 2027-01-31."
            raise AppError(422, "invalid_value", message) from exc
    if field.kind == "choice" and value not in field.options:
        message = f"“{field.name}” has to be one of: {', '.join(field.options)}."
        raise AppError(422, "invalid_value", message)
    return value.strip()


def check(
    fields: list[Field], before: dict[str, Any], sent: dict[str, Any]
) -> dict[str, str | float]:
    """The values to save. Those that are not sent stay, and an empty one is taken away."""
    by_key = {field.key: field for field in fields}
    if unknown := [key for key in sent if key not in by_key]:
        raise AppError(422, "invalid_value", f"There is no field “{unknown[0][:60]}” here.")
    # A field that was removed from the list goes with the next change.
    values = {key: value for key, value in before.items() if key in by_key}
    for key, value in sent.items():
        if value is None or value == "":
            values.pop(key, None)
        else:
            values[key] = _checked(by_key[key], value)
    for field in fields:
        if field.required and field.key not in values:
            raise AppError(422, "invalid_value", f"“{field.name}” is needed.")
    return values
