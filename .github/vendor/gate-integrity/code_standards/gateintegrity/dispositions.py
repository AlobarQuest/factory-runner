# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Dispositions: one committed file per tag, recording why it stands and who agreed.

A disposition counts only when what it says differs from the base commit's, so one merged with an
earlier change can't excuse the same weakening again.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath
from typing import Any

from code_standards.gateintegrity.model import Tag
from code_standards.gateintegrity.source import Candidate, recorded_paths
from code_standards.gateintegrity.surfaces import DISPOSITIONS_DIR
from code_standards.review.diffscope import file_at


class Status(Enum):
    """Where a tag stands. The value is what has to happen next."""

    UNRECORDED = "undo the change, or record why it's needed"
    UNREADABLE = "its disposition file can't be parsed; record it again"
    NEEDS_REVIEW = "a reviewer who didn't write the change must judge the reason"
    REJECTED = "the reviewer rejected the reason; undo the change"
    NEEDS_OWNER = "the owner must decide; ask them"
    REFUSED = "the owner decided to restore the gate; undo the change"
    RESOLVED = "resolved"


@dataclass(frozen=True)
class Judged:
    tag: Tag
    status: Status


def disposition_path(key: str) -> str:
    return f"{DISPOSITIONS_DIR}/{key}.toml"


def evidence_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _blob(candidate: Candidate, path: str) -> bytes | None:
    if candidate.head is not None:
        return file_at(candidate.repo, candidate.head, path)
    file = candidate.repo / path
    return file.read_bytes() if file.is_file() else None


def read(candidate: Candidate, key: str) -> dict[str, Any] | None:
    """The disposition recorded by this change for *key*; None when there is none.

    Raises ValueError when the file is not valid TOML.
    """
    path = disposition_path(key)
    data = _blob(candidate, path)
    if data is None:
        return None
    record = tomllib.loads(data.decode("utf-8"))
    merged = file_at(candidate.repo, candidate.base, path)
    # Values, not bytes, so touching the whitespace of an old one doesn't renew it.
    if merged is not None and _parsed_or_none(merged) == record:
        return None
    return record


def _parsed_or_none(data: bytes) -> dict[str, Any] | None:
    try:
        return tomllib.loads(data.decode("utf-8"))
    except ValueError:
        return None


def render(record: dict[str, Any]) -> str:
    """Write *record* as TOML: plain values first, then one table per nested dict."""
    lines = [f"{k} = {_toml(v)}" for k, v in record.items() if not isinstance(v, dict)]
    for name, table in record.items():
        if isinstance(table, dict):
            lines += ["", f"[{name}]", *(f"{k} = {_toml(v)}" for k, v in table.items())]
    return "\n".join(lines) + "\n"


def _toml(value: str | list[str]) -> str:
    if isinstance(value, list):
        return "[" + "".join(f"\n    {_toml(v)}," for v in value) + "\n]"
    # JSON string escapes are valid in a TOML basic string, except a raw DEL.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def status_of(tag: Tag, record: dict[str, Any] | None) -> Status:
    """The owner's word settles a tag. Without it, the reviewer's does, unless the owner must."""
    if record is None or not str(record.get("reason", "")).strip():
        return Status.UNRECORDED
    answer = record.get("decision", {}).get("answer")
    if answer == "keep":
        return Status.RESOLVED
    if answer == "restore":
        return Status.REFUSED
    verdict = record.get("review", {}).get("verdict")
    if verdict == "reject":
        return Status.REJECTED
    if tag.needs_owner or verdict == "escalate":
        return Status.NEEDS_OWNER
    if verdict == "accept":
        return Status.RESOLVED
    return Status.NEEDS_REVIEW


def judge(candidate: Candidate, tags: tuple[Tag, ...]) -> list[Judged]:
    recorded: dict[str, dict[str, Any] | None] = {}
    unreadable = set()
    for path in recorded_paths(candidate, DISPOSITIONS_DIR) if tags else []:
        key = PurePosixPath(path).stem
        try:
            recorded[key] = read(candidate, key)
        except ValueError:
            unreadable.add(key)
    return [
        Judged(tag, Status.UNREADABLE if tag.key in unreadable else _status(tag, recorded))
        for tag in tags
    ]


def _status(tag: Tag, recorded: dict[str, dict[str, Any] | None]) -> Status:
    """The tag's own disposition, or else the least settled of those that cover all its evidence.

    Work settled in parts, such as on two branches merged into one, is tagged as one larger change.
    """
    if recorded.get(tag.key) is not None:
        return _safe_status(tag, recorded[tag.key])
    needed = Counter(evidence_hash(text) for text in tag.evidence)
    statuses = [Status.RESOLVED]
    for record in recorded.values():
        if record is None or any(
            record.get(field) != getattr(tag, field) for field in ("path", "pattern", "kind")
        ):
            continue
        covers = record.get("covers")
        useful = needed & Counter(map(str, covers if isinstance(covers, list) else []))
        if useful:
            needed -= useful
            statuses.append(_safe_status(tag, record))
    if needed:
        return Status.UNRECORDED
    return min(statuses, key=list(Status).index)


def _safe_status(tag: Tag, record: dict[str, Any] | None) -> Status:
    try:
        return status_of(tag, record)
    except AttributeError:  # a table replaced with a plain value
        return Status.UNREADABLE
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
