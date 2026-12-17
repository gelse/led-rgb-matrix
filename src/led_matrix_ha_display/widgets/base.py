"""Widget base class.

A widget renders itself into a segment-sized RGB24 sub-frame; the
compositor blits sub-frames onto the full matrix. Widgets receive their
entity's fetch result via update() and are re-rendered when dirty or while
animating (scrolling ticker).

Stale-while-error grace: while the latest result is a fetch *error* and
the last good result is younger than ``stale_after`` seconds, the widget
keeps painting that last good frame scaled by ``stale_brightness``
(default 128 ≈ 50 %, ``b * level // 255``); once the data age passes
``stale_after`` the error sprite (❌) takes over and one warning is
logged. ``stale_after <= 0`` disables all of it.
"""

from __future__ import annotations

import logging
import time

from ..ha_client import EntityResult
from ..segments import Segment

log = logging.getLogger(__name__)

# Data-age states for the latest fetch result (single source of truth).
LIVE = "live"        # no error, or grace disabled: paint as usual
STALE = "stale"      # error inside the grace window: dimmed last good frame
EXPIRED = "expired"  # grace over: error sprite


def _now() -> float:
    """Monotonic clock for data age — tests patch this (never time.monotonic)."""
    return time.monotonic()


class Widget:
    """Base widget. Subclasses set REQUIRED_KEYS / OPTIONAL_KEYS and _paint."""

    REQUIRED_KEYS: frozenset[str] = frozenset()
    OPTIONAL_KEYS: frozenset[str] = frozenset()
    # Containers build children from cfg["content"] and may not appear
    # inside content themselves (slideshow).
    CONTAINER: bool = False
    # True for widgets fetched via client.get_history() instead of the
    # per-entity state path (statistics).
    NEEDS_HISTORY: bool = False

    def __init__(self, cfg: dict, segment: Segment, *,
                 stale_after: float = 0.0,
                 stale_brightness: float = 128.0) -> None:
        self.cfg = cfg
        self.segment = segment
        self.stale_after = stale_after
        self.stale_brightness = stale_brightness
        self.result: EntityResult | None = None
        self._last_ok_at: float | None = None
        self._last_ok_result: EntityResult | None = None
        self._expiry_logged = False
        self._painting_grace = False
        self._dirty = True
        self._subframe: bytes | None = None
        self._painted_state = LIVE

    def result_for(self, key: str) -> EntityResult | None:
        """Equality-gate baseline: the result already applied for store ``key``.

        Single-result widgets store it on ``self.result``; multi-entity
        widgets (Alert) override this to look up their per-key result.
        """
        return self.result

    def update(self, result: EntityResult, key: str | None = None) -> None:
        """Receive the latest fetch result; logs outage/recovery once each.

        ``key`` is the store key the result came from (e.g. ``state:<id>``).
        Subclasses that track multiple entities (Alert) use it to route the
        result; the base class ignores it.
        """
        previous = self.result
        self.result = result
        self._dirty = True
        if result.kind == "ok":
            self._mark_ok(result)
        outage_started = previous is None and result.kind != "ok"
        changed = previous is not None and (
            (previous.kind == "ok") != (result.kind == "ok")
        )
        if not (outage_started or changed):
            return  # steady state (first OK fetch is silent)
        where = (
            f'segment "{self.segment.name}" '
            f"({self.cfg.get('entity', 'n/a')})"
        )
        if result.kind == "ok":
            log.info("value available again: %s", where)
        else:
            log.warning("%s: %s", where, result.detail)

    def _mark_ok(self, result: EntityResult) -> None:
        """Record the last good result and its age; reopens the grace window."""
        self._last_ok_at = _now()
        self._last_ok_result = result
        self._expiry_logged = False

    def _stale_state(self) -> str:
        """LIVE / STALE / EXPIRED for the current result and data age.

        STALE while the latest result is an error and the last good value
        is younger than stale_after; EXPIRED afterwards, logging the one
        expiry warning per outage (flag cleared by _mark_ok).
        """
        if self._painting_grace:
            # Inside the grace paint the result is already substituted with
            # the last good one — the paint itself is the stale frame.
            return STALE
        if (self.stale_after <= 0 or self.result is None
                or self.result.kind != "error"
                or self._last_ok_at is None):
            return LIVE
        if _now() - self._last_ok_at < self.stale_after:
            return STALE
        if not self._expiry_logged:
            self._expiry_logged = True
            where = f'segment "{self.segment.name}"'
            if "entity" in self.cfg:
                where += f' ({self.cfg["entity"]})'
            log.warning("%s: stale value expired after %ss — showing error",
                        where, int(self.stale_after))
        return EXPIRED

    def wants_animation(self) -> bool:
        """True while this widget needs repeated re-rendering (ticker, grace)."""
        # Grace must animate: the loop repaints only dirty/animating widgets,
        # so otherwise the expiry crossing would never be noticed.
        return self._stale_state() == STALE

    def render(self, t: float) -> bytes:
        """Return this widget's segment-sized RGB24 sub-frame.

        Painted when data changed; repainted every call while animating.
        The grace state is recomputed on every call, so a state change
        always forces a repaint instead of serving a cached frame.
        """
        state = self._stale_state()
        if (self._dirty or self._subframe is None
                or state != self._painted_state or self.wants_animation()):
            if state == STALE:
                # Whole 0-255 (validation guarantees it) → exact integer maths.
                level = int(self.stale_brightness)
                frame = bytes(b * level // 255 for b in self._paint_grace(t))
            else:
                frame = self._paint(t)
            self._subframe = frame
            self._dirty = False
            self._painted_state = state
        return self._subframe

    def _paint_grace(self, t: float) -> bytes:
        """Paint the last good frame: substitute the stale result, then restore."""
        saved = self.result
        self.result = self._last_ok_result
        self._painting_grace = True
        try:
            return self._paint(t)
        finally:
            self._painting_grace = False
            self.result = saved

    def _paint(self, t: float) -> bytes:
        raise NotImplementedError
