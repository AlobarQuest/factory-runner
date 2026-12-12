# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""RH-15 in a structured config file: compare what the old and new documents allow."""

from __future__ import annotations

import json
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import PurePosixPath
from typing import Any

from code_standards.gateintegrity.model import FileChange

Values = dict[str, Any]
_STRICTNESS = {
    "off": 0,
    "none": 0,
    "false": 0,
    "information": 1,
    "basic": 1,
    "warning": 2,
    "standard": 2,
    "strict": 3,
    "error": 3,
    "true": 3,
}
# Excludes the portfolio's own templates and ADRs 0004 and 0009 require, plus build output. Adding
# one relaxes nothing a repo was meant to check.
_STANDARD_EXCLUDES = frozenset(
    {"*.md", "**/*.md", "**/node_modules", "**/__pycache__", "**/.*", "**/alembic"}
    | {"**/migrations", "**/build", "**/dist"}
)
_RUFF_DEFAULTS = ("E4", "E7", "E9", "F")
_PYTEST_NARROWING = re.compile(r"--ignore\S*|--deselect\S*|(?<!\S)-[km](?!\S)|--no-cov\b")


def _entries(value: Any) -> Counter[str]:
    if isinstance(value, str):
        return Counter([value])
    if isinstance(value, dict):
        return Counter(f"{k}: {v}" for k, vs in value.items() for v in _entries(vs).elements())
    return Counter(str(v) for v in value) if isinstance(value, list) else Counter()


def _gained(old: Any, new: Any) -> list[str]:
    return [f"+ {e}" for e in (_entries(new) - _entries(old)).elements()]


def _gained_exclude(old: Any, new: Any) -> list[str]:
    return [e for e in _gained(old, new) if e[2:] not in _STANDARD_EXCLUDES]


def _lost(old: Any, new: Any) -> list[str]:
    return [f"- {e}" for e in (_entries(old) - _entries(new)).elements()]


def _lost_rules(old: Any, new: Any) -> list[str]:
    """A first `select` replaces ruff's defaults, so it must name each one or a prefix of it."""
    if old is None and new is not None and "ALL" not in new:
        return [f"- {d}" for d in _RUFF_DEFAULTS if not d.startswith(tuple(_entries(new)))]
    return _lost(old, new)


def _looser_overrides(old: Any, new: Any) -> list[str]:
    return [
        e for e in _gained(old, new) if re.search(r"ignore_errors': True|disable_error_code", e)
    ]


def _narrowed_include(old: Any, new: Any) -> list[str]:
    return [f"only {new}"] if old is None and new else _lost(old, new)


def _rose(old: Any, new: Any) -> list[str]:
    if isinstance(old, int | float) and not (isinstance(new, int | float) and new <= old):
        return [f"{old} -> {'removed' if new is None else new}"]
    return []


def _fell(old: Any, new: Any) -> list[str]:
    if isinstance(old, int | float) and not (isinstance(new, int | float) and new >= old):
        return [f"{old} -> {'removed' if new is None else new}"]
    return []


def _weaker(old: Any, new: Any) -> list[str]:
    """A level lowered or dropped, or a check introduced already switched off."""
    before = _STRICTNESS.get(str(old).lower())
    after = _STRICTNESS.get(str(new).lower())
    lowered = before is not None and (after is None or after < before)
    return [f"{old} -> {new}"] if lowered or (old is None and after == 0) else []


def _enabled(old: Any, new: Any) -> list[str]:
    return ["turned on"] if new is True and old is not True else []


def _narrowed(old: Any, new: Any) -> list[str]:
    before, after = (
        Counter(_PYTEST_NARROWING.findall(v if isinstance(v, str) else " ".join(v or [])))
        for v in (old, new)
    )
    return [f"+ {flag}" for flag in (after - before).elements()]


_RULES: tuple[tuple[re.Pattern[str], Callable[[Any, Any], list[str]]], ...] = tuple(
    (re.compile(pattern), compare)
    for pattern, compare in (
        (r"^ruff\.lint\.select$", _lost_rules),
        (r"^ruff\.lint\.extend-select$", _lost),
        (r"^ruff\.(?:lint\.)?(?:extend-)?ignore$", _gained),
        (r"^ruff\.(?:lint\.)?(?:extend-)?per-file-ignores$", _gained),
        (r"^ruff\.(?:(?:lint|format)\.)?(?:extend-)?exclude$", _gained_exclude),
        (r"^ruff\.lint\.(?:mccabe|pylint)\.max-", _rose),
        (r"^pyright\.(?:typeCheckingMode|report\w+|strict\w+)$", _weaker),
        (r"^pyright\.(?:exclude|ignore)$", _gained_exclude),
        (r"^pyright\.strict$", _lost),
        (r"^pyright\.include$", _narrowed_include),
        (r"^mypy\.(?:strict|disallow_\w+|warn_\w+|check_\w+)$", _weaker),
        (r"^mypy\.ignore_(?:errors|missing_imports)$", _enabled),
        (r"^mypy\.disable_error_code$", _gained),
        (r"^mypy\.overrides$", _looser_overrides),
        (r"^pytest\.ini_options\.addopts$", _narrowed),
        (r"^pytest\.ini_options\.testpaths$", _lost),
        (r"^pytest\.ini_options\.xfail_strict$", _weaker),
        (r"^coverage\.report\.fail_under$", _fell),
        (r"^coverage\.(?:run|report)\.(?:omit|exclude_lines|exclude_also)$", _gained),
        (r"^marker\.baseline$", _gained),
        (r"^marker\.languages$", _lost),
    )
)


def _values(doc: Any, prefix: str = "") -> Values:
    """Every key path with its value, tables included, because some rules compare a whole table."""
    found: Values = {}
    for key, value in doc.items():
        found[f"{prefix}{key}"] = value
        if isinstance(value, dict):
            found.update(_values(value, f"{prefix}{key}."))
    return found


_LINT_KEYS = re.compile(
    r"^ruff\.(?=(?:extend-)?(?:select|ignore|per-file-ignores)$|(?:mccabe|pylint)\.)"
)


def _tool_values(doc: Any) -> Values:
    """*doc* by key path, with ruff's older top-level lint keys under `ruff.lint`."""
    return {_LINT_KEYS.sub("ruff.lint.", key): value for key, value in _values(doc).items()}


class Unreadable(Exception):
    """A config file that isn't valid TOML or JSON, so its values can't be compared."""


def _document(path: str, text: str | None) -> Values:
    if not text:
        return {}
    name = PurePosixPath(path).name
    try:
        if name.endswith(".json"):  # pyright allows comments in its JSON
            doc = json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))
        else:
            doc = tomllib.loads(text)
    except ValueError as exc:
        raise Unreadable(f"{path} can't be parsed: {exc}") from exc
    if name == "pyproject.toml":
        return _tool_values(doc.get("tool", {}))
    tool = {"pyrightconfig.json": "pyright", ".code-standards.toml": "marker"}.get(name, "ruff")
    return _tool_values({tool: doc})


def is_structured(path: str) -> bool:
    return PurePosixPath(path).name in (
        "pyproject.toml",
        "ruff.toml",
        ".ruff.toml",
        "pyrightconfig.json",
        ".code-standards.toml",
    )


def relaxations(change: FileChange) -> Iterator[str]:
    """One line per value that allows more than it did, naming the key and the change."""
    old = _document(change.old_path or change.path, change.old)
    new = _document(change.path, change.new)
    # A key with no old value is compared only when the file existed: a new config relaxes nothing.
    keys = sorted(old.keys() | new.keys()) if change.old is not None else []
    for key in keys:
        for pattern, compare in _RULES:
            if pattern.search(key):
                for difference in compare(old.get(key), new.get(key)):
                    yield f"{key}: {difference}"
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
