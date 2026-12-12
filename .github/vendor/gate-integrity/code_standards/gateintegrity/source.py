# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Read the diff under scan: both versions of each changed file that could carry a gate."""

from __future__ import annotations

import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from code_standards.gateintegrity import surfaces
from code_standards.gateintegrity.model import FileChange, Line, ScanError
from code_standards.review.diffscope import (
    ChangedFile,
    DiffError,
    Range,
    collect_diff,
    collect_range,
    file_at,
    merge_base,
)

_DEFAULT_BASES = ("origin/HEAD", "origin/main", "origin/master", "main", "master")


@dataclass(frozen=True)
class Candidate:
    """What is scanned: from commit `base` to commit `head`, or to the working tree."""

    repo: Path
    base: str
    head: str | None


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace"
    )


def _commit(repo: Path, rev: str) -> str | None:
    result = _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    return result.stdout.strip() if result.returncode == 0 else None


def has_commits(repo: Path) -> bool:
    return _commit(repo, "HEAD") is not None


def working_tree(repo: Path, base: str | None) -> Candidate:
    """The branch's whole change, committed or not, since it left its base."""
    for state in ("MERGE_HEAD", "rebase-merge", "rebase-apply"):
        path = _git(repo, "rev-parse", "--git-path", state).stdout.strip()
        if path and (repo / path).exists():
            raise ScanError("a merge or rebase is in progress; finish it, then scan again")
    ref = base or next((b for b in _DEFAULT_BASES if _commit(repo, b)), None)
    if ref is None:
        raise ScanError("no base branch found (tried " + ", ".join(_DEFAULT_BASES) + ")")
    try:
        return Candidate(repo, merge_base(repo, ref), None)
    except DiffError as exc:
        raise ScanError(str(exc)) from exc


def commit_range(repo: Path, base: str, head: str) -> Candidate:
    old, new = _commit(repo, base), _commit(repo, head)
    if old is None or new is None:
        raise ScanError(f"commit not found: {base if old is None else head}")
    return Candidate(repo, old, new)


def load_changes(candidate: Candidate) -> list[FileChange]:
    try:
        if candidate.head is None:
            files = collect_diff(candidate.repo, base=candidate.base).files
        else:
            files = collect_range(candidate.repo, candidate.base, candidate.head)
    except (DiffError, OSError) as exc:
        raise ScanError(f"the diff can't be read: {exc}") from exc
    loaded = (_load(candidate, file) for file in files if _relevant(file))
    return [change for change in loaded if change]


def _relevant(file: ChangedFile) -> bool:
    paths = {file.path, file.old_path or file.path}
    # A file with no suffix may be a script; its first line says so once it is read.
    return any(surfaces.surface(p) or surfaces.language(p, None) or "." not in p for p in paths)


def _is_submodule(candidate: Candidate, file: ChangedFile) -> bool:
    if file.deleted or candidate.head is not None:
        rev = candidate.base if file.deleted else candidate.head
        return _git(candidate.repo, "ls-tree", str(rev), "--", file.path).stdout.startswith(
            "160000"
        )
    return (candidate.repo / file.path).is_dir() and not (candidate.repo / file.path).is_symlink()


def _load(candidate: Candidate, file: ChangedFile) -> FileChange | None:
    """None for a submodule: it holds a commit id, not text."""
    if _is_submodule(candidate, file):
        return None
    old_path = file.old_path
    old = _text(file_at(candidate.repo, candidate.base, old_path)) if old_path else None
    if old_path and old is None:
        raise ScanError(f"{old_path} can't be read at {candidate.base[:12]}")
    new = None if file.deleted else _new_text(candidate, file.path)
    if file.is_binary and _must_be_text(file):
        added, removed = _lines_beyond(new, old), _lines_beyond(old, new)
        return FileChange(file.path, old_path, old, new, added, removed, hunks=1)
    return FileChange(
        path=file.path,
        old_path=old_path,
        old=old,
        new=new,
        added=file.added_lines,
        removed=_lines_in(old, file.removed_ranges),
        hunks=max(len(file.changed_ranges), len(file.removed_ranges)),
    )


def _lines_beyond(text: str | None, other: str | None) -> tuple[Line, ...]:
    """The numbered lines of *text* that *other* doesn't have, for a file git won't diff."""
    left = Counter((other or "").split("\n"))
    beyond = []
    for number, line in enumerate((text or "").split("\n"), start=1):
        if left[line]:
            left[line] -= 1
        else:
            beyond.append((number, line))
    return tuple(beyond)


def recorded_paths(candidate: Candidate, directory: str) -> list[str]:
    """The files directly in *directory* at the end of the change."""
    if candidate.head is None:
        return sorted(f"{directory}/{p.name}" for p in (candidate.repo / directory).glob("*.toml"))
    tree = _git(candidate.repo, "ls-tree", "-z", "--name-only", candidate.head, f"{directory}/")
    return [path for path in tree.stdout.split("\0") if path.endswith(".toml")]


def _must_be_text(file: ChangedFile) -> bool:
    """A `-diff` attribute or a stray NUL hides a source file's hunks. Any edit to a snapshot or to
    the scan's own copy is tagged whatever its hunks say, so being binary hides nothing there."""
    kind = surfaces.surface(file.path)
    if kind in ("snapshot", "scanner"):
        return False
    return bool(kind or surfaces.language(file.path, None))


def _new_text(candidate: Candidate, path: str) -> str:
    if candidate.head is not None:
        text = _text(file_at(candidate.repo, candidate.head, path))
        if text is None:
            raise ScanError(f"{path} can't be read at {candidate.head[:12]}")
        return text
    full = candidate.repo / path
    try:
        # A symlink's content, to git, is the path it points to.
        data = str(full.readlink()).encode() if full.is_symlink() else full.read_bytes()
    except OSError as exc:
        raise ScanError(f"{path} can't be read: {exc}") from exc
    return data.decode("utf-8", "replace")


def _text(data: bytes | None) -> str | None:
    return None if data is None else data.decode("utf-8", "replace")


def _lines_in(text: str | None, ranges: tuple[Range, ...]) -> tuple[Line, ...]:
    if text is None:
        return ()
    lines = text.split("\n")
    return tuple((n, lines[n - 1]) for start, end in ranges for n in range(start, end + 1))
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
