#!/usr/bin/env python3
"""Vendor the parts of the sibling QuantOS registries that fin-conventions checks against.

Each registry gives two files in tools/: <sibling>_snapshot.json with the codes, and
<sibling>_snapshot.meta.json with the provenance that qlf-sentinel contract CC-2 asks for.

settlement-calendar is copied whole, byte for byte, so that its hash can be compared with the
file at the tag. Its questions and answers come along, in tests/fixtures/settlement_calendar/,
each with a meta file in tools/settlement_calendar/.

The versions are pinned in SIBLINGS and SETTLEMENT_CALENDAR below, and only pinned tags are
fetched.

  --write --date YYYY-MM-DD  fetch the pinned tags and write the files
  --check                    fetch the same tags, rebuild the files in memory and compare
                             them byte for byte; writes nothing

Exits 1 when a committed file differs from the rebuilt one, or when the upstream file is not the
pinned version, lists an entry twice or has a format that the engine does not read. Exits 2 when
a committed file is missing or unreadable, when an upstream file has an unknown structure, or
when the network fails.

To move to a newer release: change the pin, then run --write.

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
    SETTLEMENT_ROWS,
    CannotRun,
    Report,
    argument_parser,
    date_argument,
    generated_json,
    load_json,
    meta_name,
    parse_date,
    read_bytes,
    sha256,
    write_file,
)

REVIEW_BY = "2027-03-01"
REFRESH_CADENCE = "quarterly"

Fetch = Callable[[str], bytes]


@dataclass(frozen=True)
class Release:
    """One release of a sibling registry, and the file that is taken from it."""

    name: str
    repository: str
    version: str
    commit: str
    file: str

    @property
    def snapshot(self) -> str:
        return f"tools/{self.name}_snapshot.json"

    @property
    def meta(self) -> str:
        return f"tools/{self.name}_snapshot.meta.json"

    @property
    def url(self) -> str:
        return self.url_of(self.file)

    def url_of(self, file: str) -> str:
        return (
            f"https://raw.githubusercontent.com/slimissa/{self.repository}"
            f"/refs/tags/v{self.version}/{file}"
        )


@dataclass(frozen=True)
class Sibling(Release):
    """A registry of which only the codes are kept."""

    extract: Callable[[Any], list[Any]]


@dataclass(frozen=True)
class WholeFiles(Release):
    """A registry whose files are copied as they are. rows are (upstream path, committed path)."""

    format_major: str
    rows: tuple[tuple[str, str], ...]

    @property
    def copies(self) -> dict[str, str]:
        """Every file that is copied, as committed path to upstream path."""
        return {self.snapshot: self.file, **{ours: theirs for theirs, ours in self.rows}}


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
        "2.0.3",
        "f44eb3da4b520beac1911f7c29bf6e3439e05f9e",
        "iso4217.json",
        iso4217_codes,
    ),
    Sibling(
        "iso3166",
        "iso3166",
        "1.15.12",
        "e4bdd98f6600792b2a068ae58cedecc747c22f55",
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

SETTLEMENT_CALENDAR = WholeFiles(
    "settlement_calendar",
    "settlement-calendar",
    "0.5.0",
    "ee3c432575293e926cdafa106268b6cd7b0706fe",
    "settlement_calendar.json",
    "2",
    tuple(
        (f"tests/fixtures/queries/{name}.json", f"{SETTLEMENT_ROWS}/{name}.json")
        for name in ("registry", "cases", "steps")
    ),
)
SOURCES: tuple[Sibling | WholeFiles, ...] = (*SIBLINGS, SETTLEMENT_CALENDAR)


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


def unknown_structure(url: str, error: Exception) -> CannotRun:
    return CannotRun(f"{url}: $: unknown structure ({type(error).__name__}: {error})")


def check_version(release: Release, version: Any, report: Report) -> None:
    if version != release.version:
        report.problem(
            release.url, "$.meta.version", f"is {version!r}, but the pin is {release.version!r}"
        )


def provenance(release: Release, file: str, raw: bytes, snapshot: bytes, vendored_at: str) -> Any:
    """The fields of every meta file."""
    return {
        "source": release.repository,
        "source_version": release.version,
        "source_commit": release.commit,
        "source_url": release.url_of(file),
        "source_sha256": sha256(raw),
        "snapshot_sha256": sha256(snapshot),
        "vendored_at": vendored_at,
        "review_by": REVIEW_BY,
        "refresh_cadence": REFRESH_CADENCE,
    }


def build(sibling: Sibling, raw: bytes, vendored_at: str, report: Report) -> tuple[bytes, bytes]:
    """The snapshot and its meta file, from the upstream file."""
    try:
        # Upstream files may hold floats (conversion rates), so the strict loader is not used.
        data = json.loads(raw.decode("utf-8"))
        version = data["meta"]["version"]
        codes = sibling.extract(data)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise unknown_structure(sibling.url, error) from error
    check_version(sibling, version, report)
    unique: list[Any] = []
    for code in sorted(codes, key=sort_key):
        if unique and code == unique[-1]:
            report.problem(sibling.url, "$", f"lists {code!r} more than once")
        else:
            unique.append(code)
    snapshot = generated_json({"codes": unique})
    meta = provenance(sibling, sibling.file, raw, snapshot, vendored_at)
    return snapshot, generated_json({"meta": meta})


def read_whole(source: WholeFiles, raw: bytes, report: Report) -> Any | None:
    """The data of a file that is copied whole, or None when the engine cannot read its format."""
    try:
        data = json.loads(raw.decode("utf-8"))
        version = data["meta"]["version"]
        format_version = data["meta"]["format_version"]
        major = format_version.split(".")[0]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise unknown_structure(source.url, error) from error
    check_version(source, version, report)
    if major != source.format_major:
        report.problem(
            source.url,
            "$.meta.format_version",
            f"is {format_version!r}, and the engine reads format {source.format_major} only",
        )
        return None
    return data


def build_whole(
    source: WholeFiles, fetch: Fetch, vendored_at: str, report: Report
) -> dict[str, bytes]:
    """Every copied file as it is upstream, and its meta file."""
    files: dict[str, bytes] = {}
    for ours, theirs in source.copies.items():
        raw = fetch(source.url_of(theirs))
        meta = provenance(source, theirs, raw, raw, vendored_at)
        if ours == source.snapshot:
            data = read_whole(source, raw, report)
            if data is not None:
                meta["format_version"] = data["meta"]["format_version"]
        files[ours] = raw
        files[meta_name(ours)] = generated_json({"meta": meta})
    return files


def outputs(
    source: Sibling | WholeFiles, fetch: Fetch, vendored_at: str, report: Report
) -> dict[str, bytes]:
    """The files that one registry gives, by committed path."""
    if isinstance(source, WholeFiles):
        return build_whole(source, fetch, vendored_at, report)
    snapshot, meta = build(source, fetch(source.url), vendored_at, report)
    return {source.snapshot: snapshot, source.meta: meta}


def committed_names(source: Sibling | WholeFiles) -> list[str]:
    copies = source.copies if isinstance(source, WholeFiles) else [source.snapshot]
    return [name for ours in copies for name in (ours, meta_name(ours))]


def write(args: Any, fetch: Fetch, report: Report) -> None:
    """Build everything first, and write only when nothing is wrong."""
    files: dict[str, bytes] = {}
    for source in SOURCES:
        try:
            files.update(outputs(source, fetch, args.date, report))
        except CannotRun as error:
            report.failed(error)
    if not report.problems and not report.blockers:
        for name, content in files.items():
            write_file(args.root / name, content)


def check(args: Any, fetch: Fetch, report: Report) -> None:
    for source in SOURCES:
        try:
            committed = {
                name: read_bytes(args.root / name, name) for name in committed_names(source)
            }
            meta = load_json(args.root, source.meta)
            vendored_at = (
                meta.get("meta", {}).get("vendored_at") if isinstance(meta, dict) else None
            )
            if parse_date(vendored_at) is None:
                report.problem(source.meta, "$.meta.vendored_at", "is missing or not a date")
                continue
            for name, content in outputs(source, fetch, vendored_at, report).items():
                if committed[name] != content:
                    report.problem(name, "$", f"differs from v{source.version} upstream")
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
    pins = ", ".join(f"{s.repository} v{s.version}" for s in SOURCES)
    return report.finish(f"{'wrote' if args.write else 'checked'} {pins}")


if __name__ == "__main__":
    raise SystemExit(main())
