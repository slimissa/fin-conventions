#!/usr/bin/env python3
"""Fail when a link in a tracked Markdown file points nowhere.

Reads every *.md file that git tracks. Each relative link must point to a file that git tracks,
or to a folder that holds one, in the same letter case. A #fragment that points to a Markdown file must be the anchor GitHub
gives to a heading of that file, with -1, -2 and so on for repeated headings.

Covers inline links, images, reference definitions, and href and src in HTML tags. Ignores
external URLs, code blocks, inline code and HTML comments. A link that starts with / is
relative to the repository root, as on GitHub. A fragment on another kind of file, such as #L10
on a source file, is not checked. A fragment on a folder is refused, and so is an anchor set by an
HTML id: this repository links to files, folders and headings only.

Exits 1 when a link is broken. Exits 2 outside a git repository, when a tracked file cannot be
read, and when there is no Markdown file to scan.

Usage:
  python3 tools/check_doc_links.py
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from urllib.parse import unquote

from common import CannotRun, Report, argument_parser, read_bytes, tracked_files

EXTERNAL = re.compile(r"(?:[a-zA-Z][a-zA-Z0-9+.-]*:|//)")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# A span closes on a run of as many backticks as opened it, and never crosses a blank line.
CODE_SPAN = re.compile(r"(?<![\\`])(`+)(?!`)((?:(?!\n[ \t]*\n).)+?)(?<!`)\1(?!`)", re.DOTALL)
FENCE = re.compile(r"(?:[ \t]|>|[-*+][ \t]|\d+[.)][ \t])*(`{3,}|~{3,})(.*)")
LIST_ITEM = re.compile(r"[ \t]*(?:[-*+]|\d+[.)])[ \t]")

DESTINATION = r"(?:<([^<>\n]*)>|((?:[^\s()<>]|\([^\s()]*\))+))"
INLINE_LINK = re.compile(r"(?<!\\)\]\(\s*" + DESTINATION + r"(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
DEFINITION = re.compile(r"^ {0,3}\[[^\]\n]+\]:[ \t]*" + DESTINATION, re.MULTILINE)
HTML_LINK = re.compile(r"<[a-zA-Z][^<>]*?\s(?:href|src)=(?:\"([^\"]*)\"|'([^']*)')")

ATX_HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*")
SETEXT_UNDERLINE = re.compile(r" {0,3}(?:=+|-+)[ \t]*")
NOT_A_PARAGRAPH = re.compile(r"[ \t]*(?:$|[>|]|[-*+][ \t]|\d+[.)][ \t]|(?:[-*_][ \t]*){3,}$)")


def blank(text: str) -> str:
    """Spaces of the same shape, so that line numbers stay right."""
    return re.sub(r"[^\n]", " ", text)


def without_code_blocks(text: str) -> str:
    """The text with fenced and indented code blocks and HTML comments blanked."""
    lines: list[str] = []
    fence: str | None = None
    in_list = False
    in_indented = False
    previous_blank = True
    for line in text.split("\n"):
        match = FENCE.fullmatch(line)
        if fence is not None:
            closes = match is not None and match[1].startswith(fence) and not match[2].strip()
            fence = None if closes else fence
            lines.append(blank(line))
            continue
        # The info string of a backtick fence holds no backtick; otherwise it is inline code.
        if match is not None and not (match[1][0] == "`" and "`" in match[2]):
            fence = match[1]
            lines.append(blank(line))
            previous_blank = False
            continue
        is_blank = not line.strip()
        indented = line.startswith(("    ", "\t"))
        if not is_blank:
            in_indented = indented and not in_list and (previous_blank or in_indented)
            if LIST_ITEM.match(line) and not in_indented:
                in_list = True
            elif previous_blank and not line.startswith((" ", "\t")):
                in_list = False
        lines.append(blank(line) if in_indented else line)
        previous_blank = is_blank
    return COMMENT.sub(lambda found: blank(found[0]), "\n".join(lines))


def links(text: str) -> Iterator[tuple[int, str]]:
    """(line, destination) of every link outside code."""
    prose = CODE_SPAN.sub(lambda found: blank(found[0]), without_code_blocks(text))
    found = [
        (match.start(), next(group for group in match.groups() if group is not None))
        for pattern in (INLINE_LINK, DEFINITION, HTML_LINK)
        for match in pattern.finditer(prose)
    ]
    for start, destination in sorted(found):
        yield prose.count("\n", 0, start) + 1, destination


def heading_text(source: str) -> str:
    """What a heading reads as once rendered, for the parts that change its anchor."""
    code: list[str] = []

    def keep(match: re.Match[str]) -> str:
        code.append(match[2])
        return f"\0{len(code) - 1}\0"

    text = CODE_SPAN.sub(keep, source)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", text)
    text = re.sub(r"<[^<>]+>", "", text)
    text = re.sub(r"(?<!\w)(_{1,3})(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)
    return re.sub(r"\0(\d+)\0", lambda match: code[int(match[1])], text)


def headings(text: str) -> Iterator[str]:
    lines = without_code_blocks(text).split("\n")
    for index, line in enumerate(lines):
        match = ATX_HEADING.fullmatch(line)
        if match is not None:
            yield match[1] or ""
        elif (
            index + 1 < len(lines)
            and SETEXT_UNDERLINE.fullmatch(lines[index + 1])
            and not NOT_A_PARAGRAPH.match(line)
        ):
            yield line


def anchors(text: str) -> set[str]:
    """The anchors GitHub gives to the headings of a file."""
    seen: dict[str, int] = {}
    for heading in headings(text):
        lowered = heading_text(heading).strip().lower()
        base = re.sub(r"[^\w\- ]", "", lowered).replace(" ", "-")
        anchor = base
        while anchor in seen:
            seen[base] += 1
            anchor = f"{base}-{seen[base]}"
        seen[anchor] = 0
    return set(seen)


def broken(source: str, destination: str, texts: dict[str, str], tracked: set[str]) -> str | None:
    """Why a link is broken, or None. texts holds the Markdown files."""
    if EXTERNAL.match(destination):
        return None
    location, _, fragment = destination.partition("#")
    location = unquote(location.partition("?")[0])
    if not location:
        target = source
    elif location.startswith("/"):
        target = posixpath.normpath(location.lstrip("/"))
    else:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), location))
    if target not in tracked:
        if target == "." or any(name.startswith(f"{target}/") for name in tracked):
            return "names a heading of a folder" if fragment else None
        return "points to no tracked file"
    if fragment and target in texts and unquote(fragment) not in anchors(texts[target]):
        return f"names no heading of {target}"
    return None


def main(argv: list[str] | None = None) -> int:
    args = argument_parser(__doc__).parse_args(argv)
    report = Report("check_doc_links")
    texts: dict[str, str] = {}
    tracked: set[str] = set()
    try:
        tracked = set(tracked_files(args.root))
        for name in sorted(tracked):
            if name.lower().endswith(".md"):
                texts[name] = read_bytes(args.root / name, name).decode("utf-8")
        if not texts:
            report.blocked("check_doc_links: $: no Markdown file to scan")
    except CannotRun as error:
        report.failed(error)
    except UnicodeDecodeError as error:
        report.blocked(f"check_doc_links: $: a Markdown file is not UTF-8 ({error})")
    count = 0
    for name, text in texts.items():
        for line, destination in links(text):
            count += 1
            reason = broken(name, destination, texts, tracked)
            if reason is not None:
                report.problem(name, f"line {line}", f"{destination} {reason}")
    return report.finish(f"{count} links in {len(texts)} Markdown files")


if __name__ == "__main__":
    raise SystemExit(main())
