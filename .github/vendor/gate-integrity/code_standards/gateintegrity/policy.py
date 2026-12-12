# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Whether the gate-integrity scan blocks, or only reports.

The Stop hook reads the BLOCKING line with grep, so it knows the mode even when Python can't start.
Keep it a single unindented assignment.
"""

from __future__ import annotations

import os

BLOCKING = True

MODE_ENV = "CODE_STANDARDS_GATE_INTEGRITY"


def blocking() -> bool:
    """The environment can turn blocking on, for tests. It can't turn it off."""
    return BLOCKING or os.environ.get(MODE_ENV) == "block"
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
