"""tools/vendor_fpml.py, on an invented schema and an invented coding scheme."""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from common import generated_json, sha256
from vendor_fpml import UNIVERSES, Source, Universe, main

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "fpml"
XSD = (FIXTURES / "schema.xsd").read_bytes()
XML = (FIXTURES / "scheme.xml").read_bytes()


def pin(*codes: str) -> str:
    """The hash of the file that holds these codes."""
    return sha256(generated_json({"codes": sorted(codes)}))


@dataclass
class Case:
    """A temporary repository, two archives, and the table that describes them."""

    root: Path
    schemes_zip: Path
    schema_zip: Path
    universes: tuple[Universe, ...]

    def write(self) -> int:
        args = ["--write", "--schemes-zip", str(self.schemes_zip)]
        args += ["--schema-zip", str(self.schema_zip), "--date", "2026-01-02"]
        return main(["--root", str(self.root), *args], self.universes)

    def check(self) -> int:
        return main(["--root", str(self.root), "--check"], self.universes)

    def files(self) -> dict[str, bytes]:
        return {
            p.relative_to(self.root).as_posix(): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }

    def codes(self, name: str) -> list[str]:
        path = self.root / f"tools/fpml/{name}.json"
        return json.loads(path.read_text(encoding="utf-8"))["codes"]

    def with_type(self, type_name: str, *codes: str) -> None:
        """Add a universe that expects these codes."""
        extra = replace(
            self.universes[1],
            name="extra",
            type_name=type_name,
            count=len(codes),
            snapshot_sha256=pin(*codes),
        )
        self.universes = (*self.universes, extra)


MakeCase = Callable[..., Case]


@pytest.fixture
def make_case(tmp_path: Path) -> MakeCase:
    def archive(name: str, member: str, content: bytes) -> tuple[Path, Source]:
        path = tmp_path / name
        with zipfile.ZipFile(path, "w") as opened:
            opened.writestr(member, content)
        source = Source(sha256(path.read_bytes()), member, sha256(content), "1.0.0", "1-0",
                        "2001-02-03", "https://example.org/")
        return path, source

    def make(xsd: bytes = XSD, xml: bytes = XML) -> Case:
        schemes_zip, scheme = archive("schemes.zip", "list/scheme.xml", xml)
        schema_zip, schema = archive("schema.zip", "view/schema.xsd", xsd)
        schema = replace(schema, note="Invented note.")
        uri = "http://example.org/invented-scheme"
        return Case(tmp_path / "repo", schemes_zip, schema_zip, (
            Universe("scheme", "day_count", scheme, uri, 2, pin("TEST/A", "TEST/B"),
                     is_scheme=True),
            Universe("plain", "roll", schema, "PlainEnum", 2, pin("Apple", "Pear")),
        ))

    return make


def test_write_then_check(make_case: MakeCase) -> None:
    case = make_case()
    assert case.write() == 0
    files = case.files()
    assert sorted(files) == [
        f"tools/fpml/{name}" for name in
        ("plain.json", "plain.meta.json", "scheme.json", "scheme.meta.json")
    ]
    assert (case.codes("scheme"), case.codes("plain")) == (["TEST/A", "TEST/B"], ["Apple", "Pear"])
    assert case.check() == 0
    assert case.files() == files, "--check must not write"
    assert case.write() == 0
    assert case.files() == files, "two writes must give identical bytes"
    assert not any(b"nvented desc" in content or b"must never" in content
                   for content in files.values())


@pytest.mark.parametrize(
    ("type_name", "expected"),
    [
        ("UnionEnum", ["Apple", "Pear", "Quince"]),
        ("NestedUnionEnum", ["Apple", "Medlar", "Pear", "Quince"]),
        ("AliasEnum", ["Apple", "Pear"]),
    ],
)
def test_union_and_base_types_are_followed(
    make_case: MakeCase, type_name: str, expected: list[str]
) -> None:
    case = make_case()
    case.with_type(type_name, *expected)
    assert case.write() == 0
    assert case.codes("extra") == expected


@pytest.mark.parametrize(
    ("type_name", "message"),
    [
        ("AbsentEnum", "the type AbsentEnum is not in the schema"),
        ("UndefinedMemberEnum", "refers to AbsentEnum, which this schema does not define"),
        ("ForeignMemberEnum", "refers to other:PlainEnum, which this schema does not define"),
        ("OpenMemberEnum", "takes any xsd:token, so its codes are not a closed list"),
        ("CircularEnum", "refers back to CircularEnum"),
    ],
)
def test_unresolvable_type_exits_1_and_writes_nothing(
    make_case: MakeCase, capsys: pytest.CaptureFixture[str], type_name: str, message: str
) -> None:
    case = make_case()
    case.with_type(type_name, "Apple", "Pear")
    assert case.write() == 1
    assert message in capsys.readouterr().err
    assert case.files() == {}


def test_wrong_count_exits_1(make_case: MakeCase, capsys: pytest.CaptureFixture[str]) -> None:
    case = make_case()
    case.with_type("UnionEnum", "Apple")
    assert case.write() == 1
    assert "view/schema.xsd: UnionEnum: has 3 codes, not 1" in capsys.readouterr().err


def test_write_refuses_a_list_that_does_not_match_its_pin(
    make_case: MakeCase, capsys: pytest.CaptureFixture[str]
) -> None:
    case = make_case()
    case.with_type("UnionEnum", "Apple", "Pear", "Plum")
    assert case.write() == 1
    new, old = pin("Apple", "Pear", "Quince"), pin("Apple", "Pear", "Plum")
    assert capsys.readouterr().err.splitlines() == [
        f"view/schema.xsd: UnionEnum: SHA-256 is {new}, but tools/vendor_fpml.py pins {old}"
    ]
    assert case.files() == {}


def test_code_and_meta_hash_changed_together(
    make_case: MakeCase, capsys: pytest.CaptureFixture[str]
) -> None:
    case = make_case()
    assert case.write() == 0
    path = case.root / "tools/fpml/plain.json"
    meta = case.root / "tools/fpml/plain.meta.json"
    old, forged = path.read_bytes(), generated_json({"codes": ["Apple", "Plum"]})
    path.write_bytes(forged)
    text = meta.read_text(encoding="utf-8")
    meta.write_text(text.replace(sha256(old), sha256(forged)), encoding="utf-8")
    capsys.readouterr()
    assert case.check() == 1
    assert capsys.readouterr().err.splitlines() == [
        f"tools/fpml/plain.json: $: SHA-256 is {sha256(forged)}, "
        f"but tools/vendor_fpml.py pins {sha256(old)}"
    ]


@pytest.mark.parametrize("which", ["schemes_zip", "schema_zip"])
def test_wrong_archive_hash_exits_1(
    make_case: MakeCase, capsys: pytest.CaptureFixture[str], which: str
) -> None:
    case = make_case()
    path: Path = getattr(case, which)
    path.write_bytes(path.read_bytes() + b"\0")
    assert case.write() == 1
    assert f"{path.name}: $: SHA-256 is" in capsys.readouterr().err
    assert case.files() == {}


def test_wrong_member_hash_exits_1(
    make_case: MakeCase, capsys: pytest.CaptureFixture[str]
) -> None:
    case = make_case()
    scheme, plain = case.universes
    case.universes = (scheme, replace(plain, source=replace(plain.source, member_sha256="0" * 64)))
    assert case.write() == 1
    assert "schema.zip: view/schema.xsd: SHA-256 is" in capsys.readouterr().err


@pytest.mark.parametrize("content", [b"<xsd:schema", b"", b"not xml"])
def test_unreadable_schema_exits_2(make_case: MakeCase, content: bytes) -> None:
    case = make_case(xsd=content)
    assert case.write() == 2
    assert case.files() == {}


def test_absent_archive_exits_2(make_case: MakeCase) -> None:
    case = make_case()
    case.schema_zip.unlink()
    assert case.write() == 2


def test_absent_member_exits_2(make_case: MakeCase) -> None:
    case = make_case()
    scheme, plain = case.universes
    case.universes = (scheme, replace(plain, source=replace(plain.source, member="other.xsd")))
    assert case.write() == 2


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (b"/invented-scheme<", b"/another-scheme<", "canonical URI is"),
        (b"<Version>1-0<", b"<Version>1-1<", "version is '1-1', not '1-0'"),
        (b"2001-02-03", b"2001-02-04", "publication date is '2001-02-04'"),
        (b'Id="Code"', b'Id="Other"', "the first column is not Code"),
        (b">TEST/B<", b">TEST/A<", "holds a code twice"),
    ],
)
def test_scheme_identity_is_checked(
    make_case: MakeCase, capsys: pytest.CaptureFixture[str], old: bytes, new: bytes, message: str
) -> None:
    assert old in XML
    assert make_case(xml=XML.replace(old, new)).write() == 1
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("plain.json", None, "tools/fpml/plain.json: $: is missing"),
        ("plain.meta.json", None, "tools/fpml/plain.meta.json: $: is missing"),
        ("stray.json", "{}\n", "tools/fpml/stray.json: $: is not declared"),
        ("plain.json", '{"codes": ["Apple"]}\n', "$.codes: has 1 codes, not 2"),
        ("plain.json", '{"codes": ["Pear", "Apple"]}\n', "$.codes: is not sorted"),
        ("plain.json", '{"codes": ["Pear", "Pear"]}\n', "$.codes: holds a code twice"),
        ("plain.json", '{"codes": 5}\n', "$.codes: is not a list"),
        ("plain.json", '{"codes": ["Apple", "Pear"]}\n', "$: is not in the generated layout"),
        ("plain.json", '{"codes": ["Apple", "Plum"]}\n', "snapshot_sha256: does not match"),
    ],
)
def test_check_finds_a_changed_file(
    make_case: MakeCase,
    capsys: pytest.CaptureFixture[str],
    name: str,
    content: str | None,
    message: str,
) -> None:
    case = make_case()
    case.write()
    path = case.root / "tools/fpml" / name
    if content is None:
        path.unlink()
    else:
        path.write_text(content, encoding="utf-8")
    assert case.check() == 1
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("2001-02-03", "2001-02-04", "$: differs from the table"),
        ("2026-01-02", "someday", "$.meta.vendored_at: is missing or not a date"),
    ],
)
def test_check_finds_changed_provenance(
    make_case: MakeCase, capsys: pytest.CaptureFixture[str], old: str, new: str, message: str
) -> None:
    case = make_case()
    case.write()
    path = case.root / "tools/fpml/plain.meta.json"
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    assert case.check() == 1
    assert f"tools/fpml/plain.meta.json: {message}" in capsys.readouterr().err


def test_check_with_bad_json_exits_2(make_case: MakeCase) -> None:
    case = make_case()
    case.write()
    (case.root / "tools/fpml/plain.json").write_text("{", encoding="utf-8")
    assert case.check() == 2


@pytest.mark.parametrize(
    "args", [[], ["--write"], ["--write", "--date", "2026-01-02"], ["--check", "--date", "2026-01-02"]]
)
def test_bad_arguments_exit_2(tmp_path: Path, args: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--root", str(tmp_path), *args])
    assert caught.value.code == 2


def test_committed_universes() -> None:
    assert main(["--check"]) == 0
    assert {u.name: u.count for u in UNIVERSES} == {
        "day_count_fraction": 13,
        "business_day_convention": 8,
        "roll_convention": 46,
        "compounding_method": 4,
        "stub_period_type": 4,
        "period": 5,
    }


def test_committed_meta_follows_contract_cc_2() -> None:
    for universe in UNIVERSES:
        meta = json.loads((ROOT / universe.meta).read_text(encoding="utf-8"))["meta"]
        assert {"source", "source_version", "vendored_at", "review_by", "refresh_cadence"} <= set(meta)
        assert len(meta["source_version"].split(".")) == 3
