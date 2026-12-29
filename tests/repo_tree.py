"""Build a small, valid repository from the valid fixtures and invented snapshots."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LAYERS = ("conventions", "markets", "fixings")

FPML = {
    "day_count_fraction": ["TEST/A", "TEST/B", "TEST/C", "TEST/Z"],
    "business_day_convention": ["TEST_FORWARD"],
    "roll_convention": ["TEST_DAY"],
    "period": ["TEST_W"],
    "stub_period_type": ["TEST_STUB"],
    "compounding_method": ["TEST_COMPOUND"],
}


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")


def build(root: Path) -> Path:
    """XAAA is ACTIVE, XOLD is EXPIRED and maps to XNEW. AAA and BBB are circulating."""
    root.mkdir()
    shutil.copy(ROOT / "schema.json", root / "schema.json")
    (root / "VERSION").write_text("0.0.0\n", encoding="utf-8")
    for layer in LAYERS:
        shutil.copy(ROOT / f"tests/fixtures/{layer}/valid/complete.json", root / f"{layer}.json")
    tools = root / "tools"
    for name, codes in FPML.items():
        write(tools / f"fpml/{name}.json", {"codes": codes})
    write(
        tools / "iso4217_snapshot.json",
        {
            "codes": [
                {"classification": "circulating", "code": "AAA", "status": "active"},
                {"classification": "circulating", "code": "BBB", "status": "active"},
                {"classification": None, "code": "CCC", "status": "withdrawn"},
            ]
        },
    )
    mics = {"XAAA": "ACTIVE", "XNEW": "ACTIVE", "XOLD": "EXPIRED", "XTWO": "EXPIRED"}
    write(
        tools / "iso10383_snapshot.json",
        {"codes": [{"mic": mic, "status": status} for mic, status in mics.items()]},
    )
    write(tools / "quantlib/day_counters.json", {"codes": ["Invented()", "Other()"]})
    write(tools / "exchange_calendar_snapshot.json", {"codes": ["XAAA", "XOLD"]})
    write(tools / "mic_aliases.json", [alias("XOLD", "XNEW")])
    return root


def alias(source: str, target: str) -> dict[str, str]:
    return {
        "exchange_calendar_mic": source,
        "iso10383_current_mic": target,
        "reason": "Invented reason.",
        "iso10383_evidence": "Invented evidence.",
    }


def git(root: Path, *arguments: str) -> str:
    """Run git in a test repository and return what it prints."""
    done = subprocess.run(["git", *arguments], cwd=root, check=True, capture_output=True)
    return done.stdout.decode("utf-8").strip()


def copy_repository(root: Path) -> Path:
    """A git repository with this repository's files as they are now, in one commit on main."""
    names = git(ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    root.mkdir(parents=True)
    for name in names:
        if name and (ROOT / name).is_file():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, root / name)
    git(root, "init", "--quiet", "--initial-branch=main")
    for key, value in (
        ("user.name", "Test"),
        ("user.email", "test@example.org"),
        ("commit.gpgsign", "false"),
        ("tag.gpgsign", "false"),
    ):
        git(root, "config", key, value)
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "--message", "Test repository")
    return root


def track(root: Path, files: dict[str, bytes | str]) -> Path:
    """Make root a git repository that tracks exactly these files."""
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    if files:
        subprocess.run(["git", "add", "--", *files], cwd=root, check=True)
    return root
