# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""The scan command, as `code-standards gate-scan` and, in CI, `python3 -m`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from code_standards.gateintegrity import policy
from code_standards.gateintegrity.dispositions import Judged, Status, judge
from code_standards.gateintegrity.model import ScanError, ScanResult
from code_standards.gateintegrity.scan import scan
from code_standards.gateintegrity.source import (
    Candidate,
    commit_range,
    has_commits,
    working_tree,
)
from code_standards.review.diffscope import DiffError, repo_toplevel

# The Stop hook asks only for what the author can do alone. CI asks for the whole judgment.
_HOOK_HOLDS = frozenset({Status.UNRECORDED, Status.UNREADABLE, Status.REJECTED, Status.REFUSED})


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo", default=".", metavar="PATH", help="Any directory in the repo.")
    parser.add_argument("--base", metavar="REF", help="Branch the change is measured from.")
    parser.add_argument("--head", metavar="REV", help="Scan the commits from --base to this one.")
    parser.add_argument("--commit", metavar="REV", help="Scan one commit against its first parent.")
    parser.add_argument("--hook", action="store_true", help="Hold only tags with no disposition.")
    parser.add_argument("--json", action="store_true", help="Print the whole scan as JSON.")


def _candidate(args: argparse.Namespace) -> Candidate | None:
    """None in a repo with no commits: there is no earlier gate to weaken."""
    try:
        repo = repo_toplevel(Path(args.repo))
    except DiffError as exc:
        raise ScanError(str(exc)) from exc
    if not has_commits(repo):
        return None
    if args.commit:
        return commit_range(repo, f"{args.commit}^1", args.commit)
    if args.head:
        if not args.base:
            raise ScanError("--head needs --base")
        return commit_range(repo, args.base, args.head)
    return working_tree(repo, args.base)


def format_tag(item: Judged) -> str:
    tag = item.tag
    return f"{tag.path}:{tag.line} {tag.pattern} {tag.detail} [{tag.key}] -> {item.status.value}"


def _as_json(result: ScanResult, judged: list[Judged]) -> str:
    return json.dumps(
        {
            "blocking": policy.blocking(),
            "listed": [vars(entry) for entry in result.listed],
            "tags": [
                {**vars(j.tag), "key": j.tag.key, "status": j.status.name.lower()} for j in judged
            ],
        },
        indent=2,
    )


def run_scan(args: argparse.Namespace) -> int:
    """Exit 1 only with blocking on and something held, and always print why.

    In report mode the same lines print and the exit is 0. A scan that couldn't run is held like
    an unresolved tag, never passed.
    """
    try:
        candidate = _candidate(args)
        result = scan(candidate) if candidate else ScanResult((), ())
        judged = judge(candidate, result.tags) if candidate else []
    except ScanError as exc:
        print(f"gate-integrity scan could not run: {exc}")
        return 1 if policy.blocking() else 0
    if args.json:
        print(_as_json(result, judged))
    held = [
        j for j in judged if (j.status in _HOOK_HOLDS if args.hook else j.status != Status.RESOLVED)
    ]
    if not args.json:
        for item in held:
            print(format_tag(item))
        if not args.hook:
            hunks = sum(entry.hunks for entry in result.listed)
            mode = "blocking" if policy.blocking() else "report only"
            print(
                f"gate-integrity: {hunks} hunk(s) listed in {len(result.listed)} gate file(s), "
                f"{len(judged)} tagged, {len(held)} unresolved ({mode})"
            )
    return 1 if held and policy.blocking() else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gate-scan", description=__doc__)
    add_arguments(parser)
    return run_scan(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
