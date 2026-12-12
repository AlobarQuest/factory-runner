# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Run every detector over one diff."""

from __future__ import annotations

from code_standards.gateintegrity import surfaces
from code_standards.gateintegrity.model import FileChange, Listed, ScanResult
from code_standards.gateintegrity.pragmas import pragma_tags
from code_standards.gateintegrity.relaxed import relaxed_tags
from code_standards.gateintegrity.removedtests import removed_test_tags, skip_tags
from code_standards.gateintegrity.snapshots import snapshot_tags
from code_standards.gateintegrity.source import Candidate, load_changes


def scan_changes(changes: list[FileChange]) -> ScanResult:
    listed = []
    for change in changes:
        kind = surfaces.surface(change.path) or surfaces.surface(change.old_path or change.path)
        if kind:
            listed.append(Listed(change.path, kind, change.hunks))
    tags = [
        tag
        for detect in (removed_test_tags, skip_tags, snapshot_tags, pragma_tags, relaxed_tags)
        for tag in detect(changes)
    ]
    return ScanResult(tuple(listed), tuple(sorted(tags, key=lambda t: (t.path, t.pattern, t.line))))


def scan(candidate: Candidate) -> ScanResult:
    return scan_changes(load_changes(candidate))
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
