#!/usr/bin/env python3
"""Write and check registry_release.json, the manifest of one release (contract CC-1).

The manifest lists every file a user of the registry relies on, with its size and SHA-256, the
counts per concept, and every vendored source. The files are the data, the schemas, the vendored
lists, the engine, its reference values, the source notes and the verdicts on differences. The
lists of vendored files, of engine modules and of reference values are computed, so a new one
cannot be forgotten. The manifest never lists itself.

  --write --version X.Y.Z --date YYYY-MM-DD
                      write registry_release.json from the working tree
  --check             rebuild it for the version and date it holds, and compare byte for byte
  --check-tag vX.Y.Z  read the manifest and every file it lists from that tag, and compare
                      their paths, sizes and hashes
  --check-newest-tag  the same for the highest vX.Y.Z tag; passes when there is no release yet

Files are hashed as git stores them, with LF line ends. No manifest exists before the first
release, and between two releases the working tree moves on, so --check belongs in the release
script and not in `make gate`.

Exits 1 when something differs, or when VERSION does not hold the version. Exits 2 when a file,
the tag or the manifest cannot be read, and when --check-newest-tag runs in a shallow clone,
where a release could be missed.

Usage:
  python3 tools/gen_registry_release.py --write --version 1.2.3 --date 2027-01-31
  python3 tools/gen_registry_release.py --check
  python3 tools/gen_registry_release.py --check-tag v1.2.3
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import jsonschema
from check_coverage import counts
from common import (
    LAYER_FILES,
    CannotRun,
    Report,
    argument_parser,
    date_argument,
    generated_json,
    load_json,
    meta_name,
    parse_json,
    parse_version,
    read_bytes,
    release_versions,
    run_git,
    sha256,
    vendored_files,
    version_argument,
    write_file,
)

MANIFEST = "registry_release.json"
MANIFEST_SCHEMA = "registry_release.schema.json"
REGISTRY = "fin-conventions"
FIXED_FILES = (
    *LAYER_FILES,
    "schema.json",
    MANIFEST_SCHEMA,
    "docs/source-notes.md",
    "docs/divergence_triage.json",
    "LICENSE",
    "NOTICE",
    "VERSION",
)
# (folder, name pattern). Every matching file at any depth is listed, except hidden ones.
FOLDERS = (("fin_conventions", "*.py"), ("tests/fixtures/engine", "*"))


def stored(root: Path, name: str) -> bytes:
    """A file as git stores it: .gitattributes turns CRLF into LF. Every listed file is text."""
    return read_bytes(root / name, name).replace(b"\r\n", b"\n")


def folder_files(root: Path) -> set[str]:
    """The engine and its reference values."""
    names = set()
    for folder, pattern in FOLDERS:
        found = {
            path.relative_to(root).as_posix()
            for path in (root / folder).rglob(pattern)
            if path.is_file() and not path.name.startswith(".")
        }
        if not found:
            raise CannotRun(f"{folder}: $: holds no {pattern} file")
        names |= found
    return names


def vendors(root: Path, names: list[str]) -> list[dict[str, Any]]:
    result = []
    for name in names:
        document = load_json(root, meta_name(name))
        try:
            meta = document["meta"]
            entry = {
                "name": meta["source"],
                "source_version": meta["source_version"],
                "vendored_at": meta["vendored_at"],
                "review_by": meta["review_by"],
            }
        except (KeyError, TypeError) as error:
            raise CannotRun(f"{meta_name(name)}: $.meta: has no {error}") from error
        result.append({**entry, "file": name, "sha256": sha256(stored(root, name))})
    return result


def schema_problems(manifest: Any, schema: Any, report: Report) -> None:
    try:
        jsonschema.Draft7Validator.check_schema(schema)
    except jsonschema.SchemaError as error:
        raise CannotRun(f"{MANIFEST_SCHEMA}: $: is not a usable schema") from error
    for error in jsonschema.Draft7Validator(schema).iter_errors(manifest):
        report.problem(MANIFEST, error.json_path, error.message)


def build(root: Path, version: str, released: str, report: Report) -> bytes:
    """The manifest of the working tree."""
    current = stored(root, "VERSION").decode("utf-8", "replace").strip()
    if current != version:
        report.problem("VERSION", "$", f"holds {current}, not {version}")
    vendored = vendored_files(root)
    metas = {meta_name(name) for name in vendored}
    names = sorted({*FIXED_FILES, *folder_files(root), *vendored, *metas})
    files = []
    for name in names:
        content = stored(root, name)
        files.append({"path": name, "bytes": len(content), "sha256": sha256(content)})
    try:
        schema_version = load_json(root, "conventions.json")["meta"]["schema_version"]
    except (KeyError, TypeError) as error:
        raise CannotRun("conventions.json: $.meta.schema_version: is missing") from error
    manifest = {
        "registry": REGISTRY,
        "version": version,
        "schema_version": schema_version,
        "released": released,
        "tag": f"v{version}",
        "files": files,
        "counts": counts(root),
        "vendors": vendors(root, vendored),
    }
    schema_problems(manifest, load_json(root, MANIFEST_SCHEMA), report)
    return generated_json(manifest)


def check(root: Path, report: Report) -> str:
    """Compare the committed manifest with a rebuilt one, and name the files that differ."""
    committed = stored(root, MANIFEST)
    manifest = parse_json(committed, MANIFEST)
    before = len(report.problems)
    schema_problems(manifest, load_json(root, MANIFEST_SCHEMA), report)
    if len(report.problems) > before:
        return "a manifest that does not follow its schema"
    rebuilt = build(root, manifest["version"], manifest["released"], report)
    if rebuilt != committed:
        old = {entry["path"]: entry for entry in manifest["files"]}
        new = {entry["path"]: entry for entry in parse_json(rebuilt, MANIFEST)["files"]}
        for name in sorted(old.keys() | new.keys()):
            if old.get(name) != new.get(name):
                state = "is not listed" if name not in old else "differs from the manifest"
                report.problem(name, "$", state if name in new else "is listed but not part of it")
        report.problem(
            MANIFEST,
            "$",
            f"is not what --write gives; run python3 tools/gen_registry_release.py --write "
            f"--version {manifest['version']} --date {manifest['released']}, and commit it",
        )
    return f"v{manifest['version']}, {len(manifest['files'])} files"


def check_tag(root: Path, tag: str, report: Report) -> str:
    """Check a release from its tag alone, whatever the working tree holds."""
    commit = f"refs/tags/{tag}"
    listing = run_git(["ls-tree", "-r", "-z", "--name-only", commit], root)
    present = set(listing.decode("utf-8").split("\0")[:-1])

    def read(name: str) -> bytes:
        return run_git(["show", f"{commit}:{name}"], root)

    for name in (MANIFEST, MANIFEST_SCHEMA):
        if name not in present:
            report.problem(tag, name, "is not in the release")
    if report.problems:
        return tag
    manifest = parse_json(read(MANIFEST), MANIFEST)
    schema_problems(manifest, parse_json(read(MANIFEST_SCHEMA), MANIFEST_SCHEMA), report)
    if report.problems:
        return tag
    if f"v{manifest['version']}" != tag or manifest["tag"] != tag:
        report.problem(tag, MANIFEST, f"describes {manifest['tag']}")
    for entry in manifest["files"]:
        name = entry["path"]
        if name not in present:
            report.problem(tag, name, "is listed but not in the release")
            continue
        content = read(name)
        if len(content) != entry["bytes"]:
            report.problem(tag, name, f"has {len(content)} bytes, not {entry['bytes']}")
        if sha256(content) != entry["sha256"]:
            report.problem(tag, name, f"SHA-256 is {sha256(content)}, not {entry['sha256']}")
    return f"{tag}, {len(manifest['files'])} files read from the tag"


def newest_tag(root: Path) -> str | None:
    if run_git(["rev-parse", "--is-shallow-repository"], root).strip() != b"false":
        raise CannotRun("git: $: this clone is shallow, so a release tag could be missing")
    names = run_git(["tag", "--list"], root).decode("utf-8", "replace").splitlines()
    versions = release_versions(names)
    return "v" + ".".join(str(part) for part in max(versions)) if versions else None


def tag_argument(text: str) -> str:
    if not text.startswith("v") or parse_version(text[1:]) is None:
        raise argparse.ArgumentTypeError(f"{text!r} is not a tag such as v1.2.3")
    return text


def run(args: Any, report: Report) -> str:
    """Do what the arguments ask, and return the text of the summary line."""
    if args.write:
        content = build(args.root, args.version, args.date, report)
        if not report.problems:
            write_file(args.root / MANIFEST, content)
        return f"wrote {MANIFEST} for v{args.version}"
    if args.check:
        return check(args.root, report)
    tag = args.check_tag or newest_tag(args.root)
    if tag is None:
        return "no vX.Y.Z tag exists, so there is no release to check"
    return check_tag(args.root, tag, report)


def main(argv: list[str] | None = None) -> int:
    parser = argument_parser(__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help=f"write {MANIFEST}")
    mode.add_argument("--check", action="store_true", help="compare it with the working tree")
    mode.add_argument("--check-tag", type=tag_argument, metavar="vX.Y.Z", help="check one release")
    mode.add_argument("--check-newest-tag", action="store_true", help="check the newest release")
    parser.add_argument("--version", type=version_argument, help="required with --write")
    parser.add_argument("--date", type=date_argument, help="release date, required with --write")
    args = parser.parse_args(argv)
    if args.write and None in (args.version, args.date):
        parser.error("--write requires --version and --date")
    if not args.write and (args.version, args.date) != (None, None):
        parser.error("--version and --date go with --write only")

    report = Report("gen_registry_release")
    done = ""
    try:
        done = run(args, report)
    except CannotRun as error:
        report.failed(error)
    return report.finish(done)


if __name__ == "__main__":
    raise SystemExit(main())
