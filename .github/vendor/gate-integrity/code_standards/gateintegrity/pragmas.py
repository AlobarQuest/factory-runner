# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""RH-13: a comment added that silences a checker."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator

from code_standards.gateintegrity import surfaces
from code_standards.gateintegrity.model import FileChange, Line, Moved, Tag, evidence_at, target_of
from code_standards.gateintegrity.pysource import split_source
from code_standards.gateintegrity.vendor.gstack.idioms import PRAGMA_IDIOMS


def _comments(text: str, language: str) -> list[str]:
    return split_source(text)[1] if language == "python" else text.split("\n")


def _pragma(comment: str) -> str | None:
    for idiom in PRAGMA_IDIOMS:
        match = idiom.search(comment)
        if match:
            return " ".join(match[0].split())
    return None


def _pragmas(text: str | None, lines: tuple[Line, ...], language: str) -> Iterator[tuple[int, str]]:
    if not text:
        return
    comments = _comments(text, language)
    for number, _ in lines:
        pragma = _pragma(comments[number - 1])
        if pragma:
            yield number, pragma


def _kept_pragmas(change: FileChange, language: str) -> Iterator[tuple[str, str]]:
    """(pragma, target) for each removed pragma whose line may have been edited in place.

    When the same code is back without its pragma, the pragma was taken off it, not edited.
    """
    removed = dict(change.removed)
    bare = {text.strip() for _, text in change.added}
    for number, pragma in _pragmas(change.old, change.removed, language):
        code = re.split(r"#|//|/\*", removed[number])[0].strip()
        if not code or code not in bare:
            yield pragma, target_of(change.old, number)


def pragma_tags(changes: list[FileChange]) -> Iterator[Tag]:
    """A pragma is excused when the diff also removes it: its line was edited, or moved."""
    moved = Moved(changes)
    for change in changes:
        language = surfaces.language(change.path, change.new)
        if language is None or surfaces.is_generated(change.path):
            continue
        removed = Counter(_kept_pragmas(change, language))
        texts = dict(change.added)
        hits = []
        for number, pragma in _pragmas(change.new, change.added, language):
            text = texts[number].strip()
            place = (pragma, target_of(change.new, number))
            if removed[place]:
                removed[place] -= 1
            elif not moved.claim(change, number):
                hits.append((number, pragma, text))
        if hits:
            more = f" (and {len(hits) - 1} more)" if len(hits) > 1 else ""
            yield Tag(
                path=change.path,
                pattern="RH-13",
                kind="suppression-added",
                line=hits[0][0],
                detail=f"suppression added: {hits[0][1]}{more}",
                evidence=tuple(evidence_at(change, number, text) for number, _, text in hits),
            )
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
