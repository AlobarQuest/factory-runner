# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Split Python source into what is code and what is a comment, by token.

A pragma inside a string is data, and a `def test_` inside one is not a test. The tokenizer answers
that exactly and reads the same on every Python version, which an AST doesn't.
"""

from __future__ import annotations

import io
import tokenize


def split_source(text: str) -> tuple[list[str], list[str]]:
    """(code lines, comment lines), one entry per source line.

    Strings and comments are blanked from the code; everything but comments from the comments.
    Source that doesn't tokenize comes back whole in both, so nothing in it is missed.
    """
    lines = text.split("\n")
    code = [list(line) for line in lines]
    comments = [""] * len(lines)
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                comments[token.start[0] - 1] = token.string
            if token.type in _BLANKED:
                _blank(code, token.start, token.end)
    except (tokenize.TokenError, SyntaxError):
        return lines, lines
    return ["".join(line) for line in code], comments


_BLANKED = {tokenize.COMMENT, tokenize.STRING, tokenize.FSTRING_MIDDLE} | (
    {tokenize.TSTRING_MIDDLE} if hasattr(tokenize, "TSTRING_MIDDLE") else set()
)


def _blank(code: list[list[str]], start: tuple[int, int], end: tuple[int, int]) -> None:
    for row in range(start[0] - 1, min(end[0], len(code))):
        first = start[1] if row == start[0] - 1 else 0
        last = end[1] if row == end[0] - 1 else len(code[row])
        for column in range(first, min(last, len(code[row]))):
            code[row][column] = " "
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
