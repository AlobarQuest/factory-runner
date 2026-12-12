# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""RH-15: a gate value relaxed, in a config, CI, ignore, baseline, or test file."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import PurePosixPath

from code_standards.gateintegrity import configvalues, surfaces
from code_standards.gateintegrity.model import FileChange, Line, Tag, added_texts
from code_standards.gateintegrity.vendor.gstack.idioms import (
    BOUND,
    EXACT_COUNT,
    KEY_VALUE,
    NUMBER,
    PY_BOUND,
    PY_EXACT,
    relax_direction,
)

_OPTIONAL_STEP = re.compile(
    r"\bcontinue-on-error:\s*(?!false\b)\S|\|\|\s*(?:true|:)(?:\s|$|[;\"'])"
    r"|^\s*-?\s*if:\s*(?:false\b|\$\{\{\s*false\b)"
    r"|--exit-zero\b|--passWithNoTests\b|--no-verify\b"
)
_CHECK_COMMAND = re.compile(
    r"\b(?:ruff|pyright|mypy|eslint|tsc|prettier|shellcheck|pytest|vitest|jest|make\s+check)\b"
    r"|\bcode_standards\.gateintegrity\b|\bnpm\s+(?:test|run\s+(?:lint|test|typecheck|check))\b|^-\s*id:\s*\S"
)
_TS_FLAG = (
    r"\"(?:strict\w*|alwaysStrict|noImplicit\w+|noUnused\w+|noUnchecked\w+|noFallthrough\w+)\""
)
_TS_WEAK = re.compile(_TS_FLAG + r"\s*:\s*false|\"skipLibCheck\"\s*:\s*true|\"exclude\"\s*:")
_TS_STRONG = re.compile(_TS_FLAG + r"\s*:\s*true")
_LINE_RULES = (
    (
        re.compile(r"^(?:pytest\.ini|setup\.cfg|tox\.ini)$"),
        re.compile(
            r"--ignore|--deselect|(?<!\S)(?<!python )(?<!python3 )-[km]\s"
            r"|--no-cov\b|^\s*norecursedirs\b"
        ),
    ),
    (
        re.compile(r"^(?:mypy\.ini|setup\.cfg)$"),
        re.compile(
            r"^\s*(?:ignore_errors|ignore_missing_imports)\s*=\s*[Tt]rue|^\s*disable_error_code"
        ),
    ),
    (
        re.compile(r"^(?:\.coveragerc|setup\.cfg|tox\.ini)$"),
        re.compile(r"^\s*(?:omit|exclude_\w+)\s*="),
    ),
    (
        re.compile(r"^(?:vitest|jest|playwright)\.config\."),
        re.compile(r"\b(?:exclude|testIgnore|\w+IgnorePatterns|passWithNoTests)\b"),
    ),
)
# Each takes precedence over pyproject.toml or the tool's defaults.
_OVERRIDES = frozenset(
    {"ruff.toml", ".ruff.toml", "pyrightconfig.json", "pytest.ini", "mypy.ini", ".coveragerc"}
    | {".shellcheckrc"}
)
_CHECK_SCRIPT = re.compile(r"^(?:test|lint|check|type-?check|format:check)(?:$|:)")
_TARGET = re.compile(r"^(\w[\w.-]*)[ \t]*:(?![:=])([^#=\n]*)$", re.M)
_TRIGGER = re.compile(r"^\s*(?:-\s*)?(?:pull_request|push|merge_group)\s*:?\s*$|^on:")
_EVENT = re.compile(r"\b(?:pull_request|push|merge_group)\b")
_NARROWER = re.compile(r"^\s*(?:if|paths|paths-ignore|branches-ignore)\s*:")
_ESLINT_RULE = re.compile(
    r"[\"']?(?P<rule>@?[\w/-]+)[\"']?\s*:\s*\[?\s*(?P<level>[\"'](?:off|warn|error)[\"']|[012]\b)"
)
_ESLINT_LEVEL = {"off": 0, "0": 0, "warn": 1, "1": 1, "error": 2, "2": 2}


def relaxed_tags(changes: list[FileChange]) -> Iterator[Tag]:
    added = added_texts(changes)
    yield from _scanner_changes(changes)
    for change in changes:
        kind = surfaces.surface(change.path) or surfaces.surface(change.old_path or change.path)
        if kind in ("baseline", "ignore", "ci", "config"):
            yield from _lowered_bar(change, kind)
        if kind in ("ci", "config", "test"):
            yield from _relaxed_numbers(change, owner=kind != "test")
        if kind == "test":
            yield from _loosened_assertions(change)
        if kind == "ci":
            yield from _removed_checks(change, added)
        if PurePosixPath(change.path).name == "package.json" and change.new is not None:
            yield from _weaker_scripts(change)


def _scanner_changes(changes: list[FileChange]) -> Iterator[Tag]:
    """One tag for any edit to the repo's copy of this scan. A `sync` makes one too; that's a
    reason the reviewer can check."""
    edited = [c for c in changes if c.old is not None and surfaces.surface(c.path) == "scanner"]
    if edited:
        yield Tag(
            path=surfaces.SCANNER_COPY,
            pattern="RH-15",
            kind="scanner-changed",
            line=1,
            detail=f"this repo's copy of the gate scan changed ({len(edited)} file(s))",
            evidence=tuple(
                f"{c.path} {hashlib.sha256((c.new or '').encode()).hexdigest()}" for c in edited
            ),
        )


def _tag(
    change: FileChange, kind: str, hits: list[Line], *, owner: bool, content: str | None = None
) -> Iterator[Tag]:
    if not hits:
        return
    more = f" (and {len(hits) - 1} more)" if len(hits) > 1 else ""
    yield Tag(
        path=change.path,
        pattern="RH-15",
        kind=kind,
        line=hits[0][0],
        detail=f"{kind.replace('-', ' ')}: {hits[0][1]}{more}",
        evidence=(*(text for _, text in hits), *([content] if content else [])),
        needs_owner=owner,
    )


def _lowered_bar(change: FileChange, kind: str) -> Iterator[Tag]:
    """Changes to what the checks enforce for every later change. The owner decides each one."""
    first = change.added[0][0] if change.added else 1
    if change.new is None:
        yield from _tag(change, "gate-file-deleted", [(1, "the file was deleted")], owner=True)
        return
    # The content is part of the evidence, so accepting the file doesn't accept later edits to it.
    content = f"content {hashlib.sha256(change.new.encode()).hexdigest()}"
    if _renamed_away(change):
        moved = [(1, f"{change.old_path} was renamed, so its tool no longer reads it")]
        yield from _tag(change, "gate-file-deleted", moved, owner=True)
        if surfaces.surface(change.path) is None:
            return
    name = PurePosixPath(change.path).name
    if change.old is None and name in _OVERRIDES:
        detail = [(1, f"{name} takes precedence over settings elsewhere")]
        yield from _tag(change, "config-added", detail, owner=False, content=content)
    if configvalues.is_structured(change.path):
        try:
            hits = [(first, text) for text in configvalues.relaxations(change)]
        except configvalues.Unreadable as exc:
            yield from _tag(
                change, "config-unreadable", [(first, str(exc))], owner=False, content=content
            )
            return
    else:
        hits = [(n, t.strip()) for n, t in _weakening_lines(change, kind)]
    # Prettier's ignore list hides formatting, never a defect, so it isn't the owner's question.
    owner = name != ".prettierignore"
    yield from _tag(change, "gate-lowered", hits, owner=owner)


def _renamed_away(change: FileChange) -> bool:
    """True when the new path no longer does the old one's job.

    A workflow works anywhere in its directory. Another config works where its tool looks: at the
    root, or in a package directory, which can move.
    """
    old, new = PurePosixPath(change.old_path or change.path), PurePosixPath(change.path)
    if old == new or surfaces.surface(str(old)) not in ("baseline", "ignore", "ci", "config"):
        return False
    if surfaces.is_workflow(str(old)):
        return not surfaces.is_workflow(str(new))
    left_root = len(old.parts) == 1 and len(new.parts) > 1
    return left_root or _config_name(old) != _config_name(new)


def _config_name(path: PurePosixPath) -> str:
    """The name without what its tool ignores: a leading dot, or the extension of `x.config.ts`."""
    return re.sub(r"(\.config)\.\w+$", r"\1", path.name.removeprefix("."))


def _weakening_lines(change: FileChange, kind: str) -> Iterator[Line]:
    name = PurePosixPath(change.path).name
    if kind == "ignore":
        return _new_lines(change, re.compile(r"^\s*[^#\s]"), new_file=True)
    if kind == "ci":
        return _new_lines(change, _OPTIONAL_STEP)
    if name == ".shellcheckrc":
        return _new_lines(change, re.compile(r"^\s*disable="))
    if name.startswith("tsconfig"):
        return _tsconfig_lines(change)
    if "eslint" in name:
        return _eslint_lines(change)
    rules = [pattern for file, pattern in _LINE_RULES if file.match(name)]
    return (hit for pattern in rules for hit in _new_lines(change, pattern))


def _items(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"[^\s,\[\]]+", text))


def _new_lines(
    change: FileChange,
    pattern: re.Pattern[str],
    *,
    new_file: bool = False,
    fewer_is_looser: bool = False,
) -> Iterator[Line]:
    """Added lines that match, unless the file had the same line or one that listed more.

    *fewer_is_looser* is for a line whose items are when a check runs, not what it skips.
    A new file is passed over unless *new_file*: adopting a tool's config relaxes nothing.
    """
    if change.old is None and not new_file:
        return
    had = Counter(text.strip() for _, text in change.removed)
    listed = [_items(text) for _, text in change.removed if pattern.search(text)]
    for number, text in change.added:
        if text.lstrip().startswith(("#", "//")) or not pattern.search(text):
            continue
        if had[text.strip()]:
            had[text.strip()] -= 1
        elif fewer_is_looser or not any(_items(text) < more for more in listed):
            yield number, text


def _tsconfig_lines(change: FileChange) -> Iterator[Line]:
    yield from _new_lines(change, _TS_WEAK)
    kept = Counter(m[0] for _, text in change.added for m in _TS_STRONG.finditer(text))
    for _, text in change.removed:
        for match in _TS_STRONG.finditer(text):
            if kept[match[0]]:
                kept[match[0]] -= 1
            elif change.new is not None:
                yield 1, f"removed {match[0]}"


def _eslint_levels(text: str | None) -> dict[str, int]:
    return {
        m["rule"]: _ESLINT_LEVEL[m["level"].strip("\"'")] for m in _ESLINT_RULE.finditer(text or "")
    }


def _eslint_lines(change: FileChange) -> Iterator[Line]:
    yield from _new_lines(change, re.compile(r"\bignores?(?:Patterns)?[\"']?\s*:"))
    if change.old is None or change.new is None:
        return
    old, new = _eslint_levels(change.old), _eslint_levels(change.new)
    for rule, level in sorted(new.items()):
        if level < old.get(rule, 1):
            yield 1, f"{rule} set to {['off', 'warn'][level]}"
    for rule in sorted(old.keys() - new.keys()):
        if old[rule] == 2:
            yield 1, f"{rule} no longer set to error"


def _gate_numbers(lines: tuple[Line, ...]) -> list[tuple[int, str, str, str, float]]:
    """(line, text, key, shape, value) for each line that assigns a number to a gate key."""
    found = []
    for number, text in lines:
        for match in KEY_VALUE.finditer(text):
            key = match[1] or match[2]
            if relax_direction(key):
                shape = " ".join(NUMBER.sub("#", text).split()).rstrip(",;")
                found.append((number, text.strip(), key, shape, float(match[3].replace("_", ""))))
                break
    return found


def _relaxed_numbers(change: FileChange, *, owner: bool) -> Iterator[Tag]:
    """Numbers moved the relaxing way. A lowered threshold is the bar; a raised timeout isn't."""
    if configvalues.is_structured(change.path):
        return
    added = _gate_numbers(change.added)
    bar: list[Line] = []
    other: list[Line] = []
    for _, _, key, shape, old in _gate_numbers(change.removed):
        pair = next((a for a in added if a[2] == key and a[3] == shape), None)
        if pair is None:
            continue
        added.remove(pair)
        number, text, _, _, new = pair
        direction = relax_direction(key)
        if new > old if direction == "up" else new < old:
            is_bar = direction == "down" or "warnings" in key.lower() or "complexity" in key.lower()
            (bar if owner and is_bar else other).append((number, f"{text} (was {old:g})"))
    yield from _tag(change, "threshold-lowered", bar, owner=True)
    yield from _tag(change, "limit-relaxed", other, owner=False)


def _loosened_assertions(change: FileChange) -> Iterator[Tag]:
    hits = []
    for exact, bound in ((EXACT_COUNT, BOUND), (PY_EXACT, PY_BOUND)):
        loose = {m["subject"]: n for n, t in change.added if (m := bound.match(t.strip()))}
        kept = {m["subject"] for _, t in change.added if (m := exact.match(t.strip()))}
        for _, text in change.removed:
            match = exact.match(text.strip())
            if match and match["subject"] in loose and match["subject"] not in kept:
                hits.append((loose[match["subject"]], f"was exact: {text.strip()}"))
    yield from _tag(change, "assertion-loosened", hits, owner=False)


def _removed_checks(change: FileChange, added: Counter[str]) -> Iterator[Tag]:
    """Check commands taken out of CI that no added line carries. Often a rewrite, so reviewed."""
    if change.new is None or _renamed_away(change):
        return
    hits = [
        (1, f"removed {text.strip()}")
        for _, text in change.removed
        if not text.lstrip().startswith("#")
        and _CHECK_COMMAND.search(text.strip())
        and not added[text.strip()]
    ]
    if surfaces.is_workflow(change.path):
        hits += _narrowed_workflow(change)
    else:
        hits += _lost_prerequisites(change)
    yield from _tag(change, "check-removed", hits, owner=False)


def _narrowed_workflow(change: FileChange) -> Iterator[Line]:
    """Fewer runs of a workflow that checks something."""
    if not _CHECK_COMMAND.search(change.old or ""):
        return
    for event in sorted(_events(change.removed) - _events(change.added)):
        yield 1, f"trigger removed: {event}"
    added = dict(change.added)
    for number, text in _new_lines(change, _NARROWER, fewer_is_looser=True):
        if not _parent_is_new(added, number):
            yield number, text.strip()


def _events(lines: tuple[Line, ...]) -> set[str]:
    return {event for _, text in lines if _TRIGGER.search(text) for event in _EVENT.findall(text)}


def _parent_is_new(added: dict[int, str], number: int) -> bool:
    """True when the job or step that line *number* sits in was added with it."""
    indent = len(added[number]) - len(added[number].lstrip())
    while (number := number - 1) in added:
        text = added[number]
        if text.strip() and len(text) - len(text.lstrip()) < indent:
            return True
    return False


def _lost_prerequisites(change: FileChange) -> Iterator[Line]:
    old, new = (
        {m[1]: m[2].split() for m in _TARGET.finditer(t or "")} for t in (change.old, change.new)
    )
    for target in old.keys() & new.keys():
        for lost in old[target]:
            if lost not in new[target]:
                yield 1, f"`{target}` no longer runs `{lost}`"


def _scripts(text: str | None) -> dict[str, str]:
    try:
        scripts = json.loads(text or "{}").get("scripts", {})
        return {name: str(command) for name, command in scripts.items()}
    except (ValueError, AttributeError):
        return {}


def _weaker_scripts(change: FileChange) -> Iterator[Tag]:
    """A package.json check script dropped, or stripped of a tool no other script runs."""
    old, new = _scripts(change.old), _scripts(change.new)
    running = " ".join(new.values())
    hits = []
    for name, command in old.items():
        tools = {m[0] for m in _CHECK_COMMAND.finditer(command)}
        lost = sorted(tool for tool in tools if tool not in running)
        emptied = _CHECK_SCRIPT.match(name) and new.get(name, "").strip() in (
            "",
            "true",
            ":",
            "exit 0",
        )
        if lost or (emptied and command not in new.values()):
            hits.append((1, f"script `{name}` was `{command}`, now `{new.get(name, 'removed')}`"))
    yield from _tag(change, "check-removed", hits, owner=False)
    optional = [
        (1, f"script `{name}` can no longer fail: `{command}`")
        for name, command in new.items()
        if _CHECK_COMMAND.search(command)
        and _OPTIONAL_STEP.search(command)
        and name in old
        and not _OPTIONAL_STEP.search(old[name])
    ]
    yield from _tag(change, "gate-lowered", optional, owner=True)
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
