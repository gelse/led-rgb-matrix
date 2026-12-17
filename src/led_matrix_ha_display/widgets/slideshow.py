"""Slideshow widget: cycles child widgets inside one segment."""

from __future__ import annotations

from ..segments import Segment

from .base import Widget


class Slideshow(Widget):
    """Shows one child widget at a time, advancing every `duration` seconds.

    The slideshow owns the segment; children are built against the same
    content rect so their sub-frames blit as-is. The slide clock is
    free-running off the render clock ``t`` — ``slot = t // duration %
    len(children)`` — so the first frame shows child 1 and data updates
    never reset or pause the timer (settled in the design interview).

    ``wants_animation()`` is always True (settled option A): the existing
    20 fps loop drives slide changes with no loop changes at all.
    """

    REQUIRED_KEYS = frozenset({"type", "segment", "content"})
    OPTIONAL_KEYS = frozenset({"duration"})
    CONTAINER = True
    DEFAULT_DURATION = 10

    def __init__(self, cfg: dict, segment: Segment,
                 children: list[Widget], *,
                 stale_after: float = 0.0,
                 stale_brightness: float = 128.0) -> None:
        super().__init__(cfg, segment, stale_after=stale_after,
                        stale_brightness=stale_brightness)
        self.duration = cfg.get("duration", self.DEFAULT_DURATION)
        self.children = children

    def wants_animation(self) -> bool:
        return True

    def _paint(self, t: float) -> bytes:
        slot = int(t // self.duration) % len(self.children)
        return self.children[slot].render(t)
