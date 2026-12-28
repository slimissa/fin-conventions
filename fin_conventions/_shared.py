"""What the modules of the engine share: reading records, and checking dates."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, NoReturn

# As the schema names them, and in the order in which Python counts them.
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class UnsupportedConvention(ValueError):
    """The record uses a kind or a rule that this engine does not implement."""


class MissingInput(ValueError):
    """The convention needs an input that was not given. The message is its name."""


def check_date(name: str, value: object) -> None:
    """A datetime is a date to Python, but its time of day would be lost without a word."""
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime.date, not {type(value).__name__}")


def is_integer(value: object) -> bool:
    """True and False are integers to Python, but nobody means a number by them."""
    return isinstance(value, int) and not isinstance(value, bool)


def refuse_float(text: str) -> NoReturn:
    raise ValueError(f"the number {text} is not an integer")


def load_records(path: str | Path, concept: str) -> dict[str, dict[str, Any]]:
    """The records of one concept in a conventions.json file, by id."""
    text = Path(path).read_text(encoding="utf-8")
    data = json.loads(text, parse_float=refuse_float, parse_constant=refuse_float)
    records: dict[str, dict[str, Any]] = {}
    for record in data["records"][concept]:
        if record["id"] in records:
            raise ValueError(f"the id {record['id']} is used twice")
        records[record["id"]] = record
    return records
