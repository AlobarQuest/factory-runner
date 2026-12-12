# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Collect the diff under review: tracked changes since the merge base plus untracked files."""

from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

Range = tuple[int, int]
AddedLine = tuple[int, str]  # (new-side line number, text)

HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_SNIFF_BYTES = 8000


class DiffError(Exception):
    """The diff under review could not be collected."""


@dataclass(frozen=True)
class ChangedFile:
    path: str
    old_path: str | None
    changed_ranges: tuple[Range, ...]
    removed_ranges: tuple[Range, ...]
    added_lines: tuple[AddedLine, ...]
    deleted: bool
    is_binary: bool


@dataclass(frozen=True)
class ReviewDiff:
    base: str
    text: str
    files: tuple[ChangedFile, ...]

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def _git(repo: Path, *args: str, ok: tuple[int, ...] = (0,)) -> bytes:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if result.returncode not in ok:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise DiffError(f"git {args[0]} failed: {detail}")
    return result.stdout


_DIFF_FLAGS = ("--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")


def _git_diff(repo: Path, *args: str, ok: tuple[int, ...] = (0,)) -> bytes:
    """Run ``git diff`` immune to user config (color, external diff, prefixes)."""
    return _git(repo, "diff", *_DIFF_FLAGS, *args, ok=ok)


def _split_lines(text: str) -> list[str]:
    """Split on ``\n`` only; str.splitlines() also splits on form feed, NEL, U+2028, etc."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", "replace")


def _merge_base(repo: Path, base: str) -> str:
    probe = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"],
        capture_output=True,
    )
    if probe.returncode != 0:
        raise DiffError(f"base ref '{base}' not found; pass --base")
    return _decode(_git(repo, "merge-base", base, "HEAD")).strip()


def _name_status(repo: Path, *revs: str) -> list[tuple[str, str | None, bool]]:
    """Return (new path, old path, deleted) per tracked change, in git's diff order."""
    fields = _decode(_git_diff(repo, "--name-status", "-z", "--find-renames", *revs)).split("\0")
    entries: list[tuple[str, str | None, bool]] = []
    i = 0
    while i < len(fields) and fields[i]:
        status = fields[i][0]
        if status in "RC":
            entries.append((fields[i + 2], fields[i + 1], False))
            i += 3
        elif status == "T":  # file to symlink or submodule: git prints a delete, then an add
            entries += [(fields[i + 1], fields[i + 1], True), (fields[i + 1], None, False)]
            i += 2
        else:
            entries.append((fields[i + 1], None if status == "A" else fields[i + 1], status == "D"))
            i += 2
    return entries


def _split_sections(unified: str) -> list[list[str]]:
    """Split a unified diff into one list of lines per file."""
    sections: list[list[str]] = []
    for line in _split_lines(unified):
        if line.startswith("diff --git "):
            sections.append([])
        if sections:
            sections[-1].append(line)
    return sections


def _parse_section(lines: list[str]) -> tuple[list[Range], list[Range], list[AddedLine], bool]:
    changed: list[Range] = []
    removed: list[Range] = []
    added: list[AddedLine] = []
    in_hunk = False
    new_line = 0
    is_binary = False
    for line in lines:
        hunk = HUNK_HEADER.match(line)
        if hunk:
            in_hunk, new_line = True, int(hunk[3])
            _add_hunk_ranges(hunk, changed, removed)
        elif in_hunk and line.startswith("+"):
            added.append((new_line, line[1:]))
            new_line += 1
        elif not in_hunk and line.startswith("Binary files "):
            is_binary = True
    return changed, removed, added, is_binary


def _add_hunk_ranges(hunk: re.Match[str], changed: list[Range], removed: list[Range]) -> None:
    old_start, new_start = int(hunk[1]), int(hunk[3])
    old_count = 1 if hunk[2] is None else int(hunk[2])
    new_count = 1 if hunk[4] is None else int(hunk[4])
    if old_count:
        removed.append((old_start, old_start + old_count - 1))
    if new_count:
        changed.append((new_start, new_start + new_count - 1))
    else:
        # Pure deletion: git reports the new-side line *before* the gap (0 at file top).
        anchor = max(new_start, 1)
        changed.append((anchor, anchor))


def _tracked_files(repo: Path, *revs: str) -> list[ChangedFile]:
    unified = _decode(_git_diff(repo, "--unified=0", "--find-renames", *revs))
    sections = _split_sections(unified)
    entries = _name_status(repo, *revs)
    if len(sections) != len(entries):
        raise DiffError("could not align git diff output with the changed file list")
    files: list[ChangedFile] = []
    for (path, old_path, deleted), lines in zip(entries, sections, strict=True):
        changed, removed, added, is_binary = _parse_section(lines)
        files.append(
            ChangedFile(
                path=path,
                old_path=old_path,
                changed_ranges=() if deleted or is_binary else tuple(changed),
                removed_ranges=() if is_binary else tuple(removed),
                added_lines=tuple(added),
                deleted=deleted,
                is_binary=is_binary,
            )
        )
    return files


def _is_binary(data: bytes) -> bool:
    if b"\0" in data[:_SNIFF_BYTES]:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _untracked_file(repo: Path, rel: str) -> tuple[ChangedFile, str]:
    data = (repo / rel).read_bytes()
    patch = _decode(_git_diff(repo, "--no-index", "--", "/dev/null", rel, ok=(0, 1)))
    binary = _is_binary(data)
    lines = [] if binary else _split_lines(data.decode("utf-8"))
    return (
        ChangedFile(
            path=rel,
            old_path=None,
            changed_ranges=((1, len(lines)),) if lines else (),
            removed_ranges=(),
            added_lines=tuple(enumerate(lines, start=1)),
            deleted=False,
            is_binary=binary,
        ),
        patch,
    )


def file_at(repo: Path, rev: str, path: str) -> bytes | None:
    """*path* (relative to the top level) as it was at *rev*; None when git can't show it."""
    result = subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{path}"], capture_output=True)
    return result.stdout if result.returncode == 0 else None


def repo_toplevel(path: Path) -> Path:
    """The top level of the work tree that contains *path*; every review path is relative to it."""
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True
    )
    if result.returncode != 0:
        detail = _decode(result.stderr).strip()
        raise DiffError(f"not a git checkout: {path}: {detail}")
    return Path(_decode(result.stdout).strip()).resolve()


def collect_diff(repo: Path, base: str = "origin/main") -> ReviewDiff:
    """Collect tracked changes since the merge base with *base*, plus untracked files.

    *repo* must be the work tree's top level (see `repo_toplevel`): git reports tracked paths
    relative to it, and untracked paths relative to the directory git runs in.
    """
    merge_base = _merge_base(repo, base)
    text = _decode(_git_diff(repo, "--find-renames", merge_base))
    files = _tracked_files(repo, merge_base)
    untracked = _decode(_git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
    for rel in filter(None, untracked.split("\0")):
        path = repo / rel
        if path.is_symlink() or not path.is_file():
            continue
        entry, patch = _untracked_file(repo, rel)
        files.append(entry)
        text += patch
    return ReviewDiff(base=merge_base, text=text, files=tuple(files))


def collect_range(repo: Path, old: str, new: str) -> tuple[ChangedFile, ...]:
    """Every file that differs between two commits. The working tree is never read."""
    return tuple(_tracked_files(repo, old, new))


def merge_base(repo: Path, base: str) -> str:
    """The commit where HEAD left *base*; raises `DiffError` when *base* doesn't resolve."""
    return _merge_base(repo, base)
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
