# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""The scan's data: file changes in, listed files and tags out."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass

Line = tuple[int, str]  # (1-based line number, text)


class ScanError(Exception):
    """The diff or a gate file could not be read, so the scan has no answer."""


@dataclass(frozen=True)
class FileChange:
    path: str
    old_path: str | None  # None when the file is new
    old: str | None  # None when the file is new
    new: str | None  # None when the file is deleted
    added: tuple[Line, ...]
    removed: tuple[Line, ...]
    hunks: int


@dataclass(frozen=True)
class Listed:
    path: str
    surface: str
    hunks: int


@dataclass(frozen=True)
class Tag:
    """One kind of weakening in one file. Factual: whether it is justified is never decided here."""

    path: str
    pattern: str
    kind: str
    line: int
    detail: str
    evidence: tuple[str, ...]
    needs_owner: bool = False

    @property
    def key(self) -> str:
        """Identifies the exact content tagged, so a disposition can't cover anything else."""
        parts = (self.path, self.pattern, self.kind, *sorted(self.evidence))
        return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class ScanResult:
    listed: tuple[Listed, ...]
    tags: tuple[Tag, ...]


def removed_texts(changes: list[FileChange]) -> Counter[str]:
    return Counter(text.strip() for c in changes for _, text in c.removed)


# A line that says nothing about which code it affects.
_BARE = re.compile(r"@|#|//|/\*|pytest\.|self\.skipTest|skip\b|collect_ignore|__test__")


def target_of(text: str | None, number: int) -> str:
    """The code that the bare skip or pragma on line *number* applies to; "" if it isn't bare."""
    lines = [line.strip() for line in (text or "").split("\n")]
    if not _BARE.match(lines[number - 1]):
        return ""
    depth = 0
    for line in lines[number - 1 :]:
        # A decorator's arguments can fill several lines; the target comes after they close.
        if line and depth <= 0 and not _BARE.match(line):
            return line
        if not line.startswith(("#", "//")):
            depth += line.count("(") - line.count(")")
    return ""


def evidence_at(change: FileChange, number: int, text: str) -> str:
    """*text* with what it applies to, so a disposition can't follow it to other code."""
    return "\n".join(filter(None, (text.strip(), target_of(change.new, number))))


class Moved:
    """Lines that left one place in the diff, so the same line elsewhere is a move.

    A bare line is a move only when the code it applies to left too.
    """

    def __init__(self, changes: list[FileChange]) -> None:
        self._left = removed_texts(changes)
        self._seen = frozenset(self._left)

    def claim(self, change: FileChange, number: int) -> bool:
        text = (change.new or "").split("\n")[number - 1].strip()
        target = target_of(change.new, number)
        if not self._left[text] or (target and target not in self._seen):
            return False
        self._left[text] -= 1
        return True


def added_texts(changes: list[FileChange]) -> Counter[str]:
    return Counter(text.strip() for c in changes for _, text in c.added)
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
