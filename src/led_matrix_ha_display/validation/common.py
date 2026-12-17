"""Shared validation primitives: Problem, type checks and key helpers.

Every problem is reported as ``<file> → <entry>: <message> — <hint>``.
The helpers here keep that wording identical across the validators.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

from ..segments import MATRIX_WIDTH

GLOBAL_FILE = "config/global.json"
DISPLAY_FILE = "config/display.json"

ENTITY_ID_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
# Packaged symbol assets, imported by the validation facade as SYMBOLS_DIR.
DEFAULT_SYMBOLS_DIR = Path(__file__).resolve().parent.parent / "symbols"


@dataclass(frozen=True)
class Problem:
    """One explained configuration problem."""

    file: str
    where: str
    message: str
    hint: str | None = None

    def format(self) -> str:
        base = f"{self.file} → {self.where}: {self.message}"
        return f"{base} — {self.hint}" if self.hint else base


# ---------------------------------------------------------------------------
# Small type helpers (bools are ints in Python — exclude them everywhere)
# ---------------------------------------------------------------------------


def is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def did_you_mean(key: str, valid: frozenset[str] | set[str]) -> str:
    match = difflib.get_close_matches(key, sorted(valid), n=1, cutoff=0.6)
    if match:
        return f'did you mean "{match[0]}"?'
    return "valid keys: " + ", ".join(sorted(valid))


def unknown_keys(entry: dict, valid: frozenset[str], file: str, where: str,
                 problems: list[Problem], *, prefix: str = "") -> None:
    for key in sorted(set(entry) - set(valid)):
        problems.append(Problem(
            file, where, f'{prefix}unknown key "{key}"',
            did_you_mean(key, valid),
        ))


def missing_keys(entry: dict, required: frozenset[str], file: str,
                 where: str, problems: list[Problem], hint: str, *,
                 prefix: str = "") -> None:
    for key in sorted(set(required) - set(entry)):
        problems.append(Problem(
            file, where, f'{prefix}missing required key "{key}"', hint,
        ))


def check_rgb(value, label: str) -> str | None:
    """Error message for an RGB triple, or None if valid."""
    if not isinstance(value, list) or len(value) != 3:
        return f"{label} must be [r, g, b] with integers 0-255"
    for i, component in enumerate(value):
        if not is_int(component) or not 0 <= component <= 255:
            return (f"{label}[{i}]: {component!r} must be an integer "
                    "between 0 and 255")
    return None


def check_brightness(value, label: str) -> str | None:
    if not is_number(value):
        return f"{label}: {value!r} must be a number 0-255"
    if not 0 <= value <= 255:
        return f"{label}: {value!r} is outside the valid range 0-255"
    if not float(value).is_integer():
        return f"{label}: {value!r} must be a whole number 0-255"
    return None


def check_coord(value, label: str) -> str | None:
    if not isinstance(value, list) or len(value) != 2:
        return f"{label} must be a two-element array [x, y]"
    for i, component in enumerate(value):
        if not is_int(component):
            return f"{label}[{i}]: {component!r} must be an integer"
        if not 0 <= component <= MATRIX_WIDTH - 1:
            return (f"{label}[{i}]: {component!r} is outside the panel — "
                    f"must be between 0 and {MATRIX_WIDTH - 1}")
    return None


def check_bool(value, label: str) -> str | None:
    if isinstance(value, bool):
        return None
    return f"{label}: {value!r} must be true or false"


def check_entity_id(value, label: str) -> str | None:
    if not isinstance(value, str) or not ENTITY_ID_RE.match(value):
        return f"{label}: {value!r} is not a valid Home Assistant entity id"
    return None
