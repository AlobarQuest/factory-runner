# code-standards:managed:start — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
"""Which files are gate surface, by path."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

PYTHON = frozenset({".py", ".pyi"})
SCRIPT = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"})
SHELL = frozenset({".sh", ".bash", ".bats"})

DISPOSITIONS_DIR = ".code-standards-dispositions"
MARKER = ".code-standards.toml"
SCANNER_COPY = ".github/vendor/gate-integrity"  # where `sync` puts this scan for CI

_GENERATED = re.compile(r"(?:^|/)(?:dist|build|vendor|node_modules|\.next)/|\.min\.js$")
_TEST_DIR = re.compile(r"(?:^|/)(?:tests?|__tests__|spec|e2e)/")
# Config under these is a test's input, not a gate of this repo.
_FIXTURE_DIR = re.compile(r"(?:^|/)(?:fixtures|testdata|__fixtures__)/")
_SCRIPT_TEST = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")
_IGNORE_FILES = frozenset({".code-standards-ignore", ".eslintignore", ".prettierignore"})
_CONFIG_FILES = frozenset(
    {
        "pyproject.toml",
        "ruff.toml",
        ".ruff.toml",
        "pyrightconfig.json",
        "pytest.ini",
        "setup.cfg",
        "tox.ini",
        ".coveragerc",
        "mypy.ini",
        ".shellcheckrc",
        "package.json",
    }
)
_CONFIG_PATTERN = re.compile(
    r"^(?:tsconfig.*\.json|\.eslintrc.*|eslint\.config\.\w+"
    r"|(?:vitest|jest|playwright)\.config\.\w+)$"
)
_CI_FILES = frozenset({"makefile", ".pre-commit-config.yaml"})
_CI_PATH = re.compile(r"^\.github/(?:workflows|actions)/.*\.ya?ml$")


def is_workflow(path: str) -> bool:
    return bool(_CI_PATH.match(path))


def is_generated(path: str) -> bool:
    return bool(_GENERATED.search(path))


def is_snapshot(path: str) -> bool:
    p = PurePosixPath(path)
    return p.suffix in (".snap", ".ambr", ".golden") or "__snapshots__" in p.parts


def is_collected_test(path: str) -> bool:
    """True when a test runner collects tests from *path* by default."""
    if is_generated(path):
        return False
    p = PurePosixPath(path)
    if p.suffix in PYTHON:
        return p.name.startswith("test_") or p.stem.endswith("_test")
    if p.suffix in SCRIPT:
        return bool(_SCRIPT_TEST.search(p.name)) or "__tests__" in p.parts
    if p.suffix in SHELL:
        return p.suffix == ".bats" or p.name.startswith("test") or p.stem.endswith("_test")
    return False


def is_test(path: str) -> bool:
    """True for a collected test file, or any source file under a test directory."""
    if is_collected_test(path):
        return True
    return bool(_TEST_DIR.search(path)) and PurePosixPath(path).suffix in PYTHON | SCRIPT | SHELL


def surface(path: str) -> str | None:
    """The kind of gate surface *path* is, or None."""
    name = PurePosixPath(path).name
    if path.startswith(f"{DISPOSITIONS_DIR}/"):
        return "disposition"
    if path.startswith(f"{SCANNER_COPY}/"):
        return "scanner"
    if is_generated(path):
        return None
    if is_snapshot(path):
        return "snapshot"
    if is_test(path):
        return "test"
    return None if _FIXTURE_DIR.search(path) else _settings_surface(path, name)


def _settings_surface(path: str, name: str) -> str | None:
    if path == MARKER:
        return "baseline"
    if name in _IGNORE_FILES:
        return "ignore"
    if _CI_PATH.match(path) or name.lower() in _CI_FILES:
        return "ci"
    if name in _CONFIG_FILES or _CONFIG_PATTERN.match(name):
        return "config"
    return None


def language(path: str, text: str | None) -> str | None:
    """ "python", "script", or "shell" for source code, else None."""
    suffix = PurePosixPath(path).suffix
    if suffix in PYTHON:
        return "python"
    if suffix in SCRIPT:
        return "script"
    if suffix in SHELL:
        return "shell"
    if not suffix and text and re.match(r"#!.*\b(?:ba|z|k)?sh\b", text):
        return "shell"
    if not suffix and text and re.match(r"#!.*\bpython", text):
        return "python"
    return None
# code-standards:managed:end — copied from code-standards by `code-standards sync`. Don't edit it here: a change to this file changes what this repo's gate check catches.
