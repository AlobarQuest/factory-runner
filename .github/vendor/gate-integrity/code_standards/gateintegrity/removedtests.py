# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""RH-1: a test removed, or a skip or focus added."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from code_standards.gateintegrity import surfaces
from code_standards.gateintegrity.model import FileChange, Line, Moved, Tag, evidence_at
from code_standards.gateintegrity.pysource import split_source
from code_standards.gateintegrity.vendor.gstack.idioms import BATS_SKIP, SKIP_IDIOMS

# Other `test.` calls, such as Playwright's `test.use` and `test.beforeEach`, declare no test.
_MODIFIERS = "only|skip|each|for|concurrent|sequential|fails|failing|fixme|todo|skipIf|runIf"
_DECLARATIONS = {
    "python": re.compile(r"^\s*(?:async\s+)?def\s+(?P<name>test\w*)\s*\("),
    # A name on a later line, as after a multi-line `it.each([`, is left out, not guessed.
    "script": re.compile(
        r"^\s*(?:it|test)(?:\.(?:"
        + _MODIFIERS
        + r"))*\s*\((?:[^'\"`]*\(?\s*(?P<q>['\"`])(?P<name>.*?)(?P=q))?"
    ),
    "shell": re.compile(
        r"^\s*(?:@test\s+(?P<q>['\"])(?P<name>.*?)(?P=q)|(?:function\s+)?(?P<fn>test\w*)\s*\(\s*\))"
    ),
}


@dataclass(frozen=True)
class _Test:
    name: str
    uncollected: bool  # in a class pytest doesn't collect by its name or its bases
    line: int
    body: tuple[str, ...]  # the declaration without its name, then the body, stripped


def _tests_in(text: str | None, language: str | None) -> list[_Test]:
    if not text or language is None:
        return []
    source = text.split("\n")
    code = split_source(text)[0] if language == "python" else _without_block_comments(source)
    found = []
    for index, line in enumerate(code):
        match = _DECLARATIONS[language].match(line)
        if match:
            name = match.groupdict().get("name") or match.groupdict().get("fn") or ""
            hidden = language == "python" and _in_plain_class(code, index)
            body = _body(source, code, index, name)
            found.append(_Test(name or line.strip(), hidden, index + 1, body))
    return found


def _without_block_comments(source: list[str]) -> list[str]:
    """Blank each comment that opens at the start of a line, the way a test is commented out."""
    inside = False
    code = []
    for line in source:
        inside = inside or line.lstrip().startswith("/*")
        code.append("" if inside else line)
        inside = inside and "*/" not in line
    return code


def _in_plain_class(code: list[str], index: int) -> bool:
    indent = _indent(code[index])
    for line in reversed(code[:index]):
        if line.strip() and _indent(line) < indent:
            declared = re.match(r"\s*class\s+(\w+)(.*)", line)
            return bool(declared) and not (declared[1].startswith("Test") or "Test" in declared[2])
    return False


def _body(source: list[str], code: list[str], start: int, name: str) -> tuple[str, ...]:
    """The test's own lines: everything indented deeper than its declaration, plus the closer."""
    indent = _indent(source[start])
    lines = [source[start].replace(name, "", 1).strip()]
    for index in range(start + 1, len(source)):
        text = source[index].strip()
        if not text:
            continue
        # A blanked line is inside a string, whose indentation says nothing.
        if code[index].strip() and _indent(source[index]) <= indent:
            if text[0] in "})]":
                lines.append(text)
                if text[0] != ")" or not text.endswith(":"):
                    break
                continue
            break
        lines.append(text)
    return tuple(lines)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _old_and_new_tests(change: FileChange) -> tuple[list[_Test], list[_Test]]:
    old_path = change.old_path or change.path
    old = _tests_in(change.old, surfaces.language(old_path, change.old))
    old = old if surfaces.is_test(old_path) else []
    # A test moved to a file no runner collects is gone, even though its text is still there.
    stopped = surfaces.is_collected_test(old_path) and not surfaces.is_collected_test(change.path)
    if stopped or not surfaces.is_test(change.path):
        return old, []
    return old, _tests_in(change.new, surfaces.language(change.path, change.new))


def _split_unmatched(old: list[_Test], new: list[_Test]) -> tuple[list[_Test], list[_Test]]:
    """The tests on each side with no same-named test on the other."""
    old_names, new_names = (Counter((t.name, t.uncollected) for t in side) for side in (old, new))
    return _beyond(old, new_names), _beyond(new, old_names)


def _beyond(tests: list[_Test], matched: Counter[tuple[str, bool]]) -> list[_Test]:
    left = Counter(matched)
    rest = []
    for test in tests:
        if left[test.name, test.uncollected]:
            left[test.name, test.uncollected] -= 1
        else:
            rest.append(test)
    return rest


def removed_test_tags(changes: list[FileChange]) -> Iterator[Tag]:
    """A removed test is excused only by the same body reappearing in the diff: a rename or move."""
    missing: list[tuple[FileChange, list[_Test]]] = []
    arrived: Counter[tuple[str, ...]] = Counter()
    for change in changes:
        gone, came = _split_unmatched(*_old_and_new_tests(change))
        missing.append((change, gone))
        # A copy that no runner collects excuses nothing.
        if surfaces.is_collected_test(change.path):
            arrived.update(t.body for t in came if not t.uncollected)
    for change, gone in missing:
        lost = []
        for test in gone:
            if arrived[test.body]:
                arrived[test.body] -= 1
            else:
                lost.append(test)
        if lost:
            yield _removed_tag(change, lost)


def _removed_tag(change: FileChange, lost: list[_Test]) -> Tag:
    names = ", ".join(t.name for t in lost[:5]) + (", ..." if len(lost) > 5 else "")
    return Tag(
        path=change.old_path or change.path,
        pattern="RH-1",
        kind="test-removed",
        line=lost[0].line,
        detail=f"{len(lost)} test(s) removed: {names}",
        evidence=tuple("\n".join((t.name, *t.body)) for t in lost),
    )


def skip_tags(changes: list[FileChange]) -> Iterator[Tag]:
    moved = Moved(changes)
    for change in changes:
        hits = []
        for number, text in _skip_lines(change):
            if not moved.claim(change, number):
                hits.append((number, text.strip()))
        if hits:
            yield Tag(
                path=change.path,
                pattern="RH-1",
                kind="test-disabled",
                line=hits[0][0],
                detail=f"skip or focus added: {hits[0][1]}" + _more(hits),
                evidence=tuple(evidence_at(change, number, text) for number, text in hits),
            )


def _skip_lines(change: FileChange) -> Iterator[Line]:
    language = surfaces.language(change.path, change.new)
    if not change.new or language is None or not surfaces.is_test(change.path):
        return
    code = split_source(change.new)[0] if language == "python" else change.new.split("\n")
    idioms = (BATS_SKIP,) if change.path.endswith(".bats") else SKIP_IDIOMS
    for number, text in change.added:
        if any(p.search(code[number - 1]) for p in idioms):
            yield number, text


def _more(hits: list[Line]) -> str:
    return f" (and {len(hits) - 1} more)" if len(hits) > 1 else ""
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
