# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""RH-3: an existing snapshot changed while the test that owns it didn't."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from pathlib import PurePosixPath

from code_standards.gateintegrity import surfaces
from code_standards.gateintegrity.model import FileChange, Tag


def _owned_by(snapshot: str, test: str) -> bool:
    """`a/__snapshots__/x.test.ts.snap` belongs to `a/x.test.ts`; `x*.golden` to a test of `x`."""
    snap, owner = PurePosixPath(snapshot), PurePosixPath(test)
    if snap.parent.name == "__snapshots__":
        return owner.parent == snap.parent.parent and owner.name.startswith(snap.name.split(".")[0])
    subject = re.sub(r"^test_|_test$", "", owner.name.split(".")[0])
    return re.match(rf"(?:test_)?{re.escape(subject)}(?![A-Za-z0-9])", snap.name) is not None


def _evidence(change: FileChange) -> tuple[str, ...]:
    lines = [f"-{t}" for _, t in change.removed] + [f"+{t}" for _, t in change.added]
    # An image snapshot has no text lines, so its content stands in for them.
    return tuple(lines) or (hashlib.sha256((change.new or "").encode()).hexdigest(),)


def snapshot_tags(changes: list[FileChange]) -> Iterator[Tag]:
    tests = [
        c.path for c in changes if surfaces.is_collected_test(c.path) and (c.added or c.removed)
    ]
    for change in changes:
        if change.old is None or not surfaces.is_snapshot(change.path):
            continue
        if change.old == change.new:
            continue
        if any(_owned_by(change.path, test) for test in tests):
            continue
        yield Tag(
            path=change.path,
            pattern="RH-3",
            kind="snapshot-regenerated",
            line=change.added[0][0] if change.added else 1,
            detail="snapshot changed but its owning test didn't",
            evidence=_evidence(change),
        )
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
