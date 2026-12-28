#!/usr/bin/env python3
"""Vendor the parts of the sibling QuantOS registries that fin-conventions checks against.

Each registry gives two files in tools/: <sibling>_snapshot.json with the codes, and
<sibling>_snapshot.meta.json with the provenance that qlf-sentinel contract CC-2 asks for.
The registry versions are pinned in SIBLINGS below, and only pinned tags are fetched.

  --write --date YYYY-MM-DD  fetch the pinned tags and write the files
  --check                    fetch the same tags, rebuild the files in memory and compare
                             them byte for byte; writes nothing

Exits 1 when a committed file differs from the rebuilt one, or when the upstream file is not
the pinned version or lists an entry twice. Exits 2 when a committed file is missing or
unreadable, when an upstream file has an unknown structure, or when the network fails.

To move to a newer release: change the pin in SIBLINGS, then run --write.

Usage:
  python3 tools/vendor_snapshots.py --check
  python3 tools/vendor_snapshots.py --write --date 2026-12-23
"""

from __future__ import annotations

import http.client
import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from common import (
    CannotRun,
    Report,
    argument_parser,
    date_argument,
    generated_json,
    load_json,
    parse_date,
    read_bytes,
    sha256,
    write_file,
)

REVIEW_BY = "2027-03-01"
REFRESH_CADENCE = "quarterly"

Fetch = Callable[[str], bytes]


@dataclass(frozen=True)
class Sibling:
    name: str
    repository: str
    version: str
    commit: str
    file: str
    extract: Callable[[Any], list[Any]]

    @property
    def snapshot(self) -> str:
        return f"tools/{self.name}_snapshot.json"

    @property
    def meta(self) -> str:
        return f"tools/{self.name}_snapshot.meta.json"

    @property
    def url(self) -> str:
        return (
            f"https://raw.githubusercontent.com/slimissa/{self.repository}"
            f"/refs/tags/v{self.version}/{self.file}"
        )


def iso4217_codes(data: Any) -> list[Any]:
    """status names the upstream list a code is in. classification is null where upstream has none."""
    groups = {
        "active": data["currencies"]["active"],
        "withdrawn": data["currencies"]["withdrawn"],
        "historical_non_iso": data["historical_non_iso"],
        "non_iso": [entry for group in data["non_iso"].values() for entry in group],
    }
    return [
        {"code": entry["code"], "status": status, "classification": entry.get("classification")}
        for status, entries in groups.items()
        for entry in entries
    ]


def iso3166_codes(data: Any) -> list[Any]:
    """A withdrawn alpha-2 that was assigned again has one entry per status."""
    return [
        {"alpha_2": entry["alpha_2"], "status": entry["status"]}
        for entries in data["countries"].values()
        for entry in entries
    ]


def iso10383_codes(data: Any) -> list[Any]:
    """Every MIC, whatever its status."""
    return [{"mic": entry["mic"], "status": entry["status"]} for entry in data["mics"]]


def exchange_calendar_codes(data: Any) -> list[Any]:
    return [entry["mic"] for entry in data["exchanges"]]


SIBLINGS = (
    Sibling(
        "iso4217",
        "iso4217",
        "2.0.1",
        "3b3f97ccd22d66869f300543421b92bc69f61afb",
        "iso4217.json",
        iso4217_codes,
    ),
    Sibling(
        "iso3166",
        "iso3166",
        "1.15.10",
        "39241a980cab7cfbbb311ce5c48b9bfa80b2f25c",
        "iso3166.json",
        iso3166_codes,
    ),
    Sibling(
        "iso10383",
        "iso10383",
        "1.2.0",
        "e21175441cb3be8db0ba8c2bd0071794755e6757",
        "iso10383.json",
        iso10383_codes,
    ),
    Sibling(
        "exchange_calendar",
        "exchange-calendar",
        "2.44.2",
        "4f88e3c6e21eef54885dec86d9434466e4461fea",
        "calendar.json",
        exchange_calendar_codes,
    ),
)


def fetch_url(url: str) -> bytes:
    """Download one file. Every network failure becomes CannotRun."""
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()
    except (OSError, http.client.HTTPException) as error:
        raise CannotRun(f"{url}: $: cannot fetch the file ({error})") from error


def sort_key(code: Any) -> list[str]:
    """Order entries by their fields as extracted, so by code first and then by status."""
    return [str(value) for value in code.values()] if isinstance(code, dict) else [str(code)]


def build(sibling: Sibling, raw: bytes, vendored_at: str, report: Report) -> tuple[bytes, bytes]:
    """The snapshot and its meta file, from the upstream file."""
    try:
        # Upstream files may hold floats (conversion rates), so the strict loader is not used.
        data = json.loads(raw.decode("utf-8"))
        version = data["meta"]["version"]
        codes = sibling.extract(data)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise CannotRun(
            f"{sibling.url}: $: unknown structure ({type(error).__name__}: {error})"
        ) from error
    if version != sibling.version:
        report.problem(
            sibling.url, "$.meta.version", f"is {version!r}, but the pin is {sibling.version!r}"
        )
    unique: list[Any] = []
    for code in sorted(codes, key=sort_key):
        if unique and code == unique[-1]:
            report.problem(sibling.url, "$", f"lists {code!r} more than once")
        else:
            unique.append(code)
    snapshot = generated_json({"codes": unique})
    meta = {
        "source": sibling.repository,
        "source_version": sibling.version,
        "source_commit": sibling.commit,
        "source_url": sibling.url,
        "source_sha256": sha256(raw),
        "snapshot_sha256": sha256(snapshot),
        "vendored_at": vendored_at,
        "review_by": REVIEW_BY,
        "refresh_cadence": REFRESH_CADENCE,
    }
    return snapshot, generated_json({"meta": meta})


def write(args: Any, fetch: Fetch, report: Report) -> None:
    """Build everything first, and write only when nothing is wrong."""
    files: dict[str, bytes] = {}
    for sibling in SIBLINGS:
        try:
            snapshot, meta = build(sibling, fetch(sibling.url), args.date, report)
            files.update({sibling.snapshot: snapshot, sibling.meta: meta})
        except CannotRun as error:
            report.failed(error)
    if not report.problems and not report.blockers:
        for name, content in files.items():
            write_file(args.root / name, content)


def check(args: Any, fetch: Fetch, report: Report) -> None:
    for sibling in SIBLINGS:
        try:
            committed = {
                name: read_bytes(args.root / name, name)
                for name in (sibling.snapshot, sibling.meta)
            }
            meta = load_json(args.root, sibling.meta)
            vendored_at = meta.get("meta", {}).get("vendored_at") if isinstance(meta, dict) else None
            if parse_date(vendored_at) is None:
                report.problem(sibling.meta, "$.meta.vendored_at", "is missing or not a date")
                continue
            rebuilt = build(sibling, fetch(sibling.url), vendored_at, report)
            for name, content in zip((sibling.snapshot, sibling.meta), rebuilt, strict=True):
                if committed[name] != content:
                    report.problem(name, "$", f"differs from v{sibling.version} upstream")
        except CannotRun as error:
            report.failed(error)


def main(argv: list[str] | None = None, fetch: Fetch = fetch_url) -> int:
    parser = argument_parser(__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="fetch the pinned tags and write")
    mode.add_argument("--check", action="store_true", help="compare, and write nothing")
    parser.add_argument("--date", type=date_argument, help="vendored_at, required with --write")
    args = parser.parse_args(argv)
    if args.write and args.date is None:
        parser.error("--write requires --date")
    if args.check and args.date is not None:
        parser.error("--check reads the date from the committed files")

    report = Report("vendor_snapshots")
    try:
        if args.write:
            write(args, fetch, report)
        else:
            check(args, fetch, report)
    except CannotRun as error:
        report.failed(error)
    pins = ", ".join(f"{s.repository} v{s.version}" for s in SIBLINGS)
    return report.finish(f"{'wrote' if args.write else 'checked'} {pins}")


if __name__ == "__main__":
    raise SystemExit(main())
