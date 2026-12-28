"""Build small files in the format of settlement-calendar, with invented calendars."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def day(text: str, status: str, evidence: str = "published") -> dict[str, Any]:
    """An entry of a dated list."""
    return {"date": text, "name": "Invented", "status": status, "evidence": evidence}


def closed(*texts: str, evidence: str = "published") -> list[dict[str, Any]]:
    return [day(text, "closed", evidence) for text in texts]


def calendar(name: str = "ZZ-TEST", **changes: Any) -> dict[str, Any]:
    """An invented calendar for 2050: open from Monday to Friday, all of it published.

    evidence is that of the whole range. Any other keyword replaces a field of the calendar.
    """
    first, last = changes.get("generation_range", ["2050-01-01", "2050-12-31"])
    span = {"from": first, "to": last, "evidence": changes.pop("evidence", "published")}
    fields: dict[str, Any] = {
        "calendar_id": name,
        "generation_range": [first, last],
        "weekend": [{"effective_from": first, "weekend_days": [5, 6]}],
        "closures": [],
        "ad_hoc_closures": [],
        "special_openings": [],
        "verification": {"coverage": {"from": first, "to": last, "sources": [span]}},
    }
    return {**fields, **changes}


def write(path: Path, *calendars: dict[str, Any], format_version: str = "2.0.0") -> Path:
    meta = {"version": "0.0.0", "format_version": format_version}
    text = json.dumps({"meta": meta, "calendars": calendars}, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")
    return path
