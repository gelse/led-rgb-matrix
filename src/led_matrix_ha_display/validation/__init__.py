"""Strict startup validation with fully explained, aggregated errors.

Every problem is collected in one run and reported as:

    <file> → <entry>: <what is wrong> — <how to fix it>

e.g.

    config/display.json → segments[1] "grid": bottom_right[0]: 70 is
    outside the panel (valid range 0-63) — use a value between 0 and 63

main.py prints each problem and exits 1 when any exist.

The validators are split by concern: shared primitives in ``common``,
global.json settings in ``global_config``, display.json segments and
widget structure in ``display``, and per-widget value rules in
``widget_checks``.
"""

from __future__ import annotations

from .common import (DEFAULT_SYMBOLS_DIR, DISPLAY_FILE, ENTITY_ID_RE,
                     GLOBAL_FILE, Problem)
from .display import (DISPLAY_KEYS, MAX_OUTLINE, OUTLINE_KEYS, SEGMENT_KEYS,
                      SEGMENT_REQUIRED, validate_custom_sources,
                      validate_segments, validate_widgets)
from .global_config import (DEFAULT_STALE_AFTER, DEFAULT_STALE_BRIGHTNESS,
                            GLOBAL_KEYS, validate_global)
from .widget_checks import (ALERT_KEYS, ALERT_REQUIRED, STATISTICS_ENTITY_KEYS,
                            STATISTICS_ENTITY_REQUIRED)

SYMBOLS_DIR = DEFAULT_SYMBOLS_DIR


def validate(raw_global: dict, raw_display: dict) -> tuple:
    """Validate both config objects; never raises for content problems.

    Returns (settings | None, segments, widget_configs, problems). With an
    empty problems list the first three are complete and usable.
    """
    problems: list[Problem] = []
    settings = validate_global(raw_global, problems)
    segments = validate_segments(raw_display, problems)
    widgets = validate_widgets(raw_display, segments, problems,
                               symbols_dir=SYMBOLS_DIR)
    validate_custom_sources(raw_display.get("widgets"), problems)
    return settings, segments, widgets, problems
