# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Gate-weakening idioms, ported from gstack's lib/gate-diff/tags.ts (MIT; see NOTICE).

Changes from the original: translated to Python; RH-4, RH-12, RH-14, and RH-16 left out; pytest
skipif, xfail, runtime skips, and collection switches, unittest, todo, fixme, and bats skips added;
pyright, pylint, coverage, and shellcheck pragmas added; languages the portfolio has no config for
left out of the pragmas.
"""

from __future__ import annotations

import re

SKIP_IDIOMS = tuple(
    re.compile(p)
    for p in (
        r"\b(?:test|it|describe|suite|context|specify|bench)\s*\.\s*(?:skip|only|skipIf|runIf|fails|todo|fixme)\b",
        r"\bx(?:it|describe|test|context|specify)\s*\(",
        r"\bf(?:it|describe)\s*\(",
        r"\bmark\.(?:skip|skipif|xfail)\b",
        r"\b__test__\s*=\s*False\b",
        r"\bcollect_ignore(?:_glob)?\b",
        r"\bpytest\.(?:skip|xfail|importorskip)\s*\(",
        r"@(?:unittest\.)?(?:skip|skipIf|skipUnless|expectedFailure)\b",
        r"\bself\.skipTest\s*\(",
        r"#\[ignore\b",
        r"\bt\.Skip\w*\(",
    )
)
# A bare `skip` statement is a skip only in a bats file.
BATS_SKIP = re.compile(r"^\s*skip\b")

PRAGMA_IDIOMS = tuple(
    re.compile(p)
    for p in (
        r"eslint-disable[\w-]*.*",
        r"@ts-(?:ignore|expect-error|nocheck)\b.*",
        r"(?:istanbul|c8|v8)\s+ignore\b.*",
        r"#\s*(?:ruff:\s*|flake8:\s*)?noqa\b.*",
        r"#\s*type:\s*ignore\b.*",
        r"#\s*pyright:\s*(?:ignore|basic|off|\w+\s*=\s*(?:false|none)).*",
        r"#\s*mypy:\s*\S.*",
        r"#\s*pylint:\s*disable\b.*",
        r"#\s*pragma:\s*no\s*cover\b.*",
        r"#\s*nosec\b.*",
        r"#\s*shellcheck\s+disable\b.*",
    )
)

# Keys whose number relaxes the gate when it goes up, or down.
GATE_KEYS_UP = (
    "timeout",
    "retries",
    "retry",
    "tolerance",
    "epsilon",
    "delta",
    "maxdiff",
    "jitter",
    "max-warnings",
    "max_warnings",
    "complexity",
)
GATE_KEYS_DOWN = (
    "threshold",
    "min_score",
    "minscore",
    "minimum",
    "coverage",
    "fail_under",
    "fail-under",
    "required",
)
NOT_GATE_KEYS = frozenset({"settimeout", "cleartimeout", "setinterval", "clearinterval"})
NUMBER = re.compile(r"-?\d[\d_]*(?:\.\d+)?(?:e[+-]?\d+)?")
KEY_VALUE = re.compile(
    r"(?:--([A-Za-z][A-Za-z0-9_-]*)[= ]|([A-Za-z_][A-Za-z0-9_-]*)[\"']?\s*(?::|=>?|\()\s*)"
    r"[\"'`]?(-?\d[\d_]*(?:\.\d+)?(?:e[+-]?\d+)?)"
)
EXACT_COUNT = re.compile(
    r"^(?P<subject>.*?)\.(?:toBe|toEqual|toStrictEqual|toHaveLength)\(\s*-?\d+(?:\.\d+)?\s*\)"
)
BOUND = re.compile(
    r"^(?P<subject>.*?)\.(?:toBeGreaterThan|toBeGreaterThanOrEqual|toBeLessThan"
    r"|toBeLessThanOrEqual|toBeTruthy|toBeDefined)\("
)
# The same relaxation in a Python assert: `assert n == 3` to `assert n >= 1`.
PY_EXACT = re.compile(r"^assert\s+(?P<subject>.+?)\s*==\s*-?\d+(?:\.\d+)?\s*(?:,.*)?$")
PY_BOUND = re.compile(r"^assert\s+(?P<subject>.+?)\s*(?:(?:>=?|<=?|!=)\s*\S.*)?$")


def relax_direction(key: str) -> str | None:
    """ "up" or "down", whichever direction of *key*'s number relaxes the gate, else None."""
    low = key.lower()
    if low in NOT_GATE_KEYS:
        return None
    if any(k in low for k in GATE_KEYS_UP):
        return "up"
    if any(k in low for k in GATE_KEYS_DOWN):
        return "down"
    return None
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
