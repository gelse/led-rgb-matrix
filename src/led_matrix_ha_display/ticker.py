"""Reusable scrolling-text ticker.

Draws a mono bitmap (text) into a horizontal area, scrolling right-to-left
and wrapping seamlessly: the text enters from the right, exits left, and a
blank gap (~2 glyph widths) follows before the next copy appears.

This module is deliberately independent of widgets — a future `text`
display widget type reuses it as-is.
"""

from __future__ import annotations

from .compositor import blit_mono
from .text import MonoBitmap

# Scroll speed: pixels per second (slow enough to stay readable).
SPEED_PX_S = 15.0
# Blank pixels between two repetitions of the text (~2 glyph widths).
GAP_PX = 12


class Ticker:
    """Scrolls one mono bitmap inside a fixed-width area."""

    def __init__(self, bitmap: MonoBitmap, area_w: int,
                 speed: float = SPEED_PX_S, gap: int = GAP_PX) -> None:
        self.bitmap = bitmap
        self.area_w = area_w
        self.speed = speed
        self.gap = gap
        self.cycle = max(1, bitmap.w + gap)

    @property
    def scrolling(self) -> bool:
        """True when the text is wider than its area and must scroll."""
        return self.bitmap.w > self.area_w

    def offset(self, t: float) -> int:
        """Horizontal scroll offset in pixels at time t (seconds)."""
        if not self.scrolling:
            return 0
        return int(t * self.speed) % self.cycle

    def draw(self, frame: bytearray, frame_w: int, frame_h: int,
             x: int, y: int, t: float, colour: tuple[int, int, int]) -> None:
        """Draw the text at (x, y), scrolled to time t, clipped to the frame."""
        if not self.scrolling:
            blit_mono(frame, frame_w, frame_h, self.bitmap.rows,
                      self.bitmap.w, x, y, colour)
            return
        offset = self.offset(t)
        blit_mono(frame, frame_w, frame_h, self.bitmap.rows,
                  self.bitmap.w, x - offset, y, colour)
        blit_mono(frame, frame_w, frame_h, self.bitmap.rows,
                  self.bitmap.w, x - offset + self.cycle, y, colour)
