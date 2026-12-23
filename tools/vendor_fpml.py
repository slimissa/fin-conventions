#!/usr/bin/env python3
"""Vendor the FpML code lists that Layer A coverage is measured against.

Each entry of UNIVERSES below gives two files in tools/fpml/: <name>.json with the codes, and
<name>.meta.json with their provenance. Only codes and provenance are kept, never the FpML
files or their descriptions. This tool reads local files and never uses the network.

  --write --schemes-zip <path> --schema-zip <path> --date YYYY-MM-DD
           verify both archives and both members against the pinned hashes, read the members in
           memory, and write the files; writes nothing when a list does not match its pin
  --check  works without the archives: the files are exactly those declared, each code list has
           the expected number of sorted, unique codes and the pinned hash, and each meta file is
           exactly what --write gives for that code list

UNIVERSES pins the SHA-256 of every code list. After a real update, --write prints the new hash
and stops: put it in UNIVERSES and run --write again, so the change shows in this file.

Exits 1 on a wrong hash, a wrong count, a type that is missing or cannot be resolved, and a
missing, undeclared or changed file. Exits 2 when an archive, a member or a JSON file cannot
be read.

An XML schema type can be a union of other types. Its codes are those of every member type,
followed recursively, plus its own.

Usage:
  python3 tools/vendor_fpml.py --check
  python3 tools/vendor_fpml.py --write --schemes-zip codelist.zip --schema-zip schema.zip \\
      --date 2026-12-23
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common import (
    CannotRun,
    Report,
    argument_parser,
    date_argument,
    generated_json,
    parse_date,
    parse_json,
    read_bytes,
    sha256,
    write_file,
)

DIRECTORY = "tools/fpml"
REVIEW_BY = "2027-03-01"
REFRESH_CADENCE = "quarterly"
XSD = "{http://www.w3.org/2001/XMLSchema}"
XSD_NAMESPACE = XSD[1:-1]


class ExtractionProblem(Exception):
    """The file was read, but does not hold what the table below says it holds."""


@dataclass(frozen=True)
class Source:
    """One member of one archive, and the provenance its universes share."""

    archive_sha256: str
    member: str
    member_sha256: str
    version: str
    version_label: str
    publication_date: str
    url: str
    note: str | None = None


@dataclass(frozen=True)
class Universe:
    """One code list. type_name is an XSD simple type, or a scheme's canonical URI.

    snapshot_sha256 pins the generated file, so that nobody can change a code and the hash in
    its meta file together without also changing this table.
    """

    name: str
    concept: str
    source: Source
    type_name: str
    count: int
    snapshot_sha256: str
    is_scheme: bool = False

    @property
    def file(self) -> str:
        return f"{DIRECTORY}/{self.name}.json"

    @property
    def meta(self) -> str:
        return f"{DIRECTORY}/{self.name}.meta.json"


SCHEMES = Source(
    archive_sha256="deed896957431b6b6bcb43877a395c5ebac70eb37791cb59b56c8072c3a5488b",
    member="codelist/day-count-fraction-2-3.xml",
    member_sha256="1f9fe6d23262c1ffff5d6f82a241009fb8c42c029ab19328a0576bd1245aadd3",
    version="2.3.0",
    version_label="2-3",
    publication_date="2021-06-25",
    url="https://www.fpml.org/spec/coding-scheme/codelist.zip",
)
SCHEMA = Source(
    archive_sha256="e04313f812a506b7472382194312e13425d056b1d6f2d872185d79f21ca35277",
    member="pretrade/fpml-main-5-14.xsd",
    member_sha256="fad30ba90915833ae3dbdf9e9f8d3471ddb5fff23283790d92d5270afa3a1e0a",
    version="5.14.5",
    version_label="5.14 REC build 5",
    publication_date="2026-10-20",
    url="https://www.fpml.org/spec/fpml-5-14-5-rec-1/",
    note=(
        "Pretrade view, downloaded from ISDA by the maintainer after sign-in on 2026-12-23. "
        "Definitions identical to the confirmation view in rosetta-models/rune-fpml at commit "
        "ae150e007f4b2533395d50be1e5bbffcd9a6e7bf."
    ),
)
UNIVERSES = (
    Universe(
        "day_count_fraction",
        "day_count",
        SCHEMES,
        "http://www.fpml.org/coding-scheme/day-count-fraction",
        13,
        "bd5adba641f785d255ecff73cd3c09729e73d6d00453e8cc9fdd84820a894020",
        is_scheme=True,
    ),
    Universe(
        "business_day_convention",
        "business_day",
        SCHEMA,
        "BusinessDayConventionEnum",
        8,
        "1ef0f3f58c6fa931b16ec05c834a5890696e66c08a41894853b0a81fa3c8dffa",
    ),
    Universe(
        "roll_convention",
        "roll",
        SCHEMA,
        "RollConventionEnum",
        46,
        "3a2847c0784448f198caf22e96dac30295f2891558a0ba33fef1b7299f07c1b4",
    ),
    Universe(
        "compounding_method",
        "compounding",
        SCHEMA,
        "CompoundingMethodEnum",
        4,
        "fbcb54df01f8acebe62554e560ec2425818b1fd31bd71cb447abe6c31b1d964f",
    ),
    Universe(
        "stub_period_type",
        "stub",
        SCHEMA,
        "StubPeriodTypeEnum",
        4,
        "0eb4c482f8bc23970f8429ed5836019ab2f89724ea4bce0e347462fa4240869e",
    ),
    Universe(
        "period",
        "frequency",
        SCHEMA,
        "PeriodExtendedEnum",
        5,
        "43044dce83eeb57f504a8932ce1ec78ef8b5216a224c11ea37e1bc886f6f7aa0",
    ),
)


def parse_xml(content: bytes, name: str) -> tuple[ET.Element, dict[str, str]]:
    """The root element, and the namespace each prefix stands for."""
    prefixes: dict[str, str] = {}
    root: ET.Element | None = None
    try:
        for event, item in ET.iterparse(io.BytesIO(content), events=("start-ns", "start")):
            if event == "start-ns":
                prefixes.setdefault(item[0], item[1])
            elif root is None:
                root = item
    except ET.ParseError as error:
        raise CannotRun(f"{name}: $: not well-formed XML ({error})") from error
    if root is None:
        raise CannotRun(f"{name}: $: holds no element")
    return root, prefixes


def schema_codes(root: ET.Element, prefixes: dict[str, str], type_name: str) -> list[str]:
    """Every code of one simple type, following unions and base types."""
    types = {node.get("name"): node for node in root.findall(f"{XSD}simpleType")}
    target = root.get("targetNamespace")

    def named(qualified: str, user: str, trail: tuple[str, ...]) -> list[str]:
        prefix, _, local = qualified.rpartition(":")
        namespace = prefixes.get(prefix)
        if namespace == XSD_NAMESPACE:
            raise ExtractionProblem(f"{user} takes any {qualified}, so its codes are not a closed list")
        if namespace != target or local not in types:
            raise ExtractionProblem(f"{user} refers to {qualified}, which this schema does not define")
        if local in trail:
            raise ExtractionProblem(f"{user} refers back to {qualified}")
        return codes(types[local], local, (*trail, local))

    def codes(node: ET.Element, label: str, trail: tuple[str, ...]) -> list[str]:
        union = node.find(f"{XSD}union")
        if union is not None:
            found = [
                code
                for member in (union.get("memberTypes") or "").split()
                for code in named(member, label, trail)
            ]
            for inline in union.findall(f"{XSD}simpleType"):
                found += codes(inline, label, trail)
            return found
        restriction = node.find(f"{XSD}restriction")
        if restriction is None:
            raise ExtractionProblem(f"{label} is neither a restriction nor a union")
        values = [item.get("value") for item in restriction.findall(f"{XSD}enumeration")]
        if values:
            return [value for value in values if value is not None]
        base = restriction.get("base")
        if base is None:
            raise ExtractionProblem(f"{label} has no enumeration and no base type")
        return named(base, label, trail)

    if type_name not in types:
        raise ExtractionProblem(f"the type {type_name} is not in the schema")
    # Two members of a union may share a value; it is still one code.
    return list(dict.fromkeys(codes(types[type_name], type_name, (type_name,))))


def scheme_codes(root: ET.Element, universe: Universe) -> list[str]:
    """The codes of a genericode scheme, after checking the scheme's identity."""
    publication = "{http://www.fpml.org/coding-scheme/documentation}publicationDate"
    for label, path, expected in (
        ("canonical URI", "Identification/CanonicalUri", universe.type_name),
        ("version", "Identification/Version", universe.source.version_label),
        (
            "publication date",
            f"Annotation/Description/{publication}",
            universe.source.publication_date,
        ),
    ):
        actual = (root.findtext(path) or "").strip()
        if actual != expected:
            raise ExtractionProblem(f"the scheme's {label} is {actual!r}, not {expected!r}")
    columns = [column.get("Id") for column in root.findall("ColumnSet/Column")]
    if columns[:1] != ["Code"]:
        raise ExtractionProblem("the first column is not Code")
    return [
        (row.findtext("Value/SimpleValue") or "").strip()
        for row in root.findall("SimpleCodeList/Row")
    ]


def list_problems(codes: Any, universe: Universe) -> list[str]:
    """What is wrong with a code list, whether just extracted or committed."""
    if not isinstance(codes, list) or not all(isinstance(c, str) and c.strip() for c in codes):
        return ["is not a list of non-empty strings"]
    problems = []
    if len(codes) != universe.count:
        problems.append(f"has {len(codes)} codes, not {universe.count}")
    if len(set(codes)) != len(codes):
        problems.append("holds a code twice")
    if codes != sorted(codes):
        problems.append("is not sorted")
    return problems


def pin_problems(snapshot: bytes, universe: Universe) -> list[str]:
    """Whether the generated file is the one that UNIVERSES pins."""
    actual = sha256(snapshot)
    if actual == universe.snapshot_sha256:
        return []
    return [f"SHA-256 is {actual}, but tools/vendor_fpml.py pins {universe.snapshot_sha256}"]


def meta_file(universe: Universe, snapshot: bytes, vendored_at: str) -> bytes:
    source = universe.source
    meta = {
        "source": "FpML",
        "source_version": source.version,
        "source_version_label": source.version_label,
        "canonical_uri" if universe.is_scheme else "type_name": universe.type_name,
        "publication_date": source.publication_date,
        "source_url": source.url,
        "source_file": source.member,
        "source_sha256": source.member_sha256,
        "archive_sha256": source.archive_sha256,
        "snapshot_sha256": sha256(snapshot),
        "licence": "FpML Public License 3.0",
        "licensor": "International Swaps and Derivatives Association, Inc.",
        "vendored_at": vendored_at,
        "review_by": REVIEW_BY,
        "refresh_cadence": REFRESH_CADENCE,
    }
    if source.note is not None:
        meta["source_note"] = source.note
    return generated_json({"meta": meta})


def read_member(path: Path, source: Source, report: Report) -> bytes | None:
    """The verified member, or None after reporting a wrong hash. Nothing is extracted to disk."""
    archive = read_bytes(path, path.name)
    if sha256(archive) != source.archive_sha256:
        report.problem(
            path.name, "$", f"SHA-256 is {sha256(archive)}, not {source.archive_sha256}"
        )
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as opened:
            member = opened.read(source.member)
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError) as error:
        raise CannotRun(f"{path.name}: {source.member}: cannot read the member ({error})") from error
    if sha256(member) != source.member_sha256:
        report.problem(
            path.name, source.member, f"SHA-256 is {sha256(member)}, not {source.member_sha256}"
        )
        return None
    return member


def write(args: Any, universes: tuple[Universe, ...], report: Report) -> None:
    """Extract everything first, and write only when nothing is wrong."""
    files: dict[str, bytes] = {}
    for path, is_scheme in ((args.schemes_zip, True), (args.schema_zip, False)):
        selected = [universe for universe in universes if universe.is_scheme == is_scheme]
        for source in dict.fromkeys(universe.source for universe in selected):
            try:
                member = read_member(path, source, report)
                if member is None:
                    continue
                root, prefixes = parse_xml(member, source.member)
            except CannotRun as error:
                report.failed(error)
                continue
            for universe in selected:
                if universe.source != source:
                    continue
                try:
                    codes = sorted(
                        scheme_codes(root, universe)
                        if is_scheme
                        else schema_codes(root, prefixes, universe.type_name)
                    )
                except ExtractionProblem as error:
                    report.problem(source.member, universe.type_name, str(error))
                    continue
                snapshot = generated_json({"codes": codes})
                for problem in [
                    *list_problems(codes, universe),
                    *pin_problems(snapshot, universe),
                ]:
                    report.problem(source.member, universe.type_name, problem)
                files[universe.file] = snapshot
                files[universe.meta] = meta_file(universe, snapshot, args.date)
    if not report.problems and not report.blockers:
        for name, content in files.items():
            write_file(args.root / name, content)


def check(root: Path, universes: tuple[Universe, ...], report: Report) -> None:
    declared = {name for universe in universes for name in (universe.file, universe.meta)}
    directory = root / DIRECTORY
    present = {p.relative_to(root).as_posix() for p in directory.rglob("*") if not p.is_dir()}
    for name in sorted(declared - present):
        report.problem(name, "$", "is missing")
    for name in sorted(present - declared):
        report.problem(name, "$", "is not declared in tools/vendor_fpml.py")
    for universe in universes:
        if not {universe.file, universe.meta} <= present:
            continue
        try:
            snapshot = read_bytes(root / universe.file, universe.file)
            meta_bytes = read_bytes(root / universe.meta, universe.meta)
            data = parse_json(snapshot, universe.file)
            document = parse_json(meta_bytes, universe.meta)
        except CannotRun as error:
            report.failed(error)
            continue
        codes = data.get("codes") if isinstance(data, dict) else None
        problems = list_problems(codes, universe)
        for problem in problems:
            report.problem(universe.file, "$.codes", problem)
        if not problems and snapshot != generated_json({"codes": codes}):
            report.problem(universe.file, "$", "is not in the generated layout")
        for problem in pin_problems(snapshot, universe):
            report.problem(universe.file, "$", problem)
        meta = document.get("meta") if isinstance(document, dict) else None
        meta = meta if isinstance(meta, dict) else {}
        if meta.get("snapshot_sha256") != sha256(snapshot):
            report.problem(
                universe.meta, "$.meta.snapshot_sha256", f"does not match {universe.file}"
            )
        elif parse_date(meta.get("vendored_at")) is None:
            report.problem(universe.meta, "$.meta.vendored_at", "is missing or not a date")
        elif meta_bytes != meta_file(universe, snapshot, meta["vendored_at"]):
            report.problem(universe.meta, "$", "differs from the table in tools/vendor_fpml.py")


def main(argv: list[str] | None = None, universes: tuple[Universe, ...] = UNIVERSES) -> int:
    parser = argument_parser(__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="read the archives and write")
    mode.add_argument("--check", action="store_true", help="check offline, and write nothing")
    parser.add_argument("--schemes-zip", type=Path, help="the FpML coding-schemes archive")
    parser.add_argument("--schema-zip", type=Path, help="the FpML schema archive")
    parser.add_argument("--date", type=date_argument, help="vendored_at, required with --write")
    args = parser.parse_args(argv)
    inputs = (args.schemes_zip, args.schema_zip, args.date)
    if args.write and None in inputs:
        parser.error("--write requires --schemes-zip, --schema-zip and --date")
    if args.check and inputs != (None, None, None):
        parser.error("--check takes no archive and no date")

    report = Report("vendor_fpml")
    try:
        if args.write:
            write(args, universes, report)
        else:
            check(args.root, universes, report)
    except CannotRun as error:
        report.failed(error)
    total = sum(universe.count for universe in universes)
    done = "wrote" if args.write else "checked"
    return report.finish(f"{done} {len(universes)} universes, {total} codes")


if __name__ == "__main__":
    raise SystemExit(main())
