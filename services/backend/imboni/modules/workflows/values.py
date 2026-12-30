"""Values that steps pass on. Fixed operations only: nothing here runs code or expressions."""

import re
from collections.abc import Mapping
from datetime import date, timedelta
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any, Literal

from imboni.core.errors import AppError

Operator = Literal[
    "equals",
    "not_equals",
    "contains",
    "not_contains",
    "greater_than",
    "less_than",
    "is_empty",
    "is_not_empty",
]
Operation = Literal[
    "text",
    "uppercase",
    "lowercase",
    "shorten",
    "add",
    "subtract",
    "multiply",
    "divide",
    "round",
    "add_days",
]
NEEDS_ARGUMENT = ("shorten", "add", "subtract", "multiply", "divide", "round", "add_days")
RUN_FIELDS = {"id": "Run ID", "date": "Date it started", "workflow": "Workflow name"}
# {{step.value}}
_REFERENCE = re.compile(r"\{\{\s*([a-z0-9_]{1,40})\.([a-z0-9_]{1,40})\s*\}\}")
LONGEST = 50_000
Known = Mapping[str, Mapping[str, Any]]


def references(template: str) -> list[tuple[str, str]]:
    return _REFERENCE.findall(template)


def fill(template: str, known: Known, most: int = LONGEST) -> str:
    """One pass: a value that looks like a reference itself stays plain text. A step that was
    left out gives nothing."""

    def value(match: re.Match[str]) -> str:
        found = known.get(match[1], {}).get(match[2])
        return "" if found is None else str(found)

    return _REFERENCE.sub(value, template)[:most].strip()


def _number(value: str) -> Decimal:
    try:
        number = Decimal(value.strip().replace(" ", ""))
    except InvalidOperation as exc:
        raise AppError(422, "not_a_number", f"“{value[:80]}” is not a number.") from exc
    if not number.is_finite() or abs(number) > Decimal("1e15"):
        raise AppError(422, "not_a_number", f"“{value[:80]}” is too large to calculate with.")
    return number


def _plain(number: Decimal) -> str:
    shown = f"{number:.10f}".rstrip("0").rstrip(".")
    return "0" if shown in ("-0", "") else shown


def holds(value: str, operator: Operator, compare: str) -> bool:
    a, b = value.strip().casefold(), compare.strip().casefold()
    match operator:
        case "equals":
            return a == b
        case "not_equals":
            return a != b
        case "contains":
            return b in a
        case "not_contains":
            return b not in a
        case "is_empty":
            return not a
        case "is_not_empty":
            return bool(a)
        case "greater_than":
            return _number(a) > _number(b)
        case "less_than":
            return _number(a) < _number(b)


def change(operation: Operation, value: str, argument: str) -> str:
    match operation:
        case "text":
            return value
        case "uppercase":
            return value.upper()
        case "lowercase":
            return value.lower()
        case "add_days":
            try:
                return str(date.fromisoformat(value.strip()) + timedelta(int(_number(argument))))
            except (ValueError, OverflowError) as exc:
                raise AppError(
                    422, "not_a_date", f"“{value[:80]}” is not a date like 2027-01-31."
                ) from exc
        case "shorten":
            return value[: max(0, int(_number(argument)))]
    a, b = _number(value), _number(argument)
    match operation:
        case "add":
            return _plain(a + b)
        case "subtract":
            return _plain(a - b)
        case "multiply":
            return _plain(a * b)
        case "round":
            return _plain(round(a, max(0, min(10, int(b)))))
        case "divide":
            try:
                return _plain(a / b)
            except (DivisionByZero, InvalidOperation) as exc:
                raise AppError(422, "divided_by_zero", "It can't divide by zero.") from exc
