"""Segment geometry for the display configuration.

A segment is an axis-aligned rectangle of the matrix with *inclusive*
coordinates: both top_left and bottom_right pixels belong to the segment.
Origin is the top-left pixel, y grows downward, valid range 0-63.
"""

from __future__ import annotations

from dataclasses import dataclass

MATRIX_WIDTH = 64
MATRIX_HEIGHT = 64


@dataclass(frozen=True)
class Segment:
    """A named rectangular region of the matrix (inclusive bounds).

    Optionally carries a segment outline: a ring of ``outline_size`` pixels
    drawn inside the rectangle (default 0 = no outline).  Widgets render
    into :meth:`content_rect`, the rectangle minus that ring.
    """

    name: str
    x0: int
    y0: int
    x1: int
    y1: int
    outline_size: int = 0
    outline_colour: tuple[int, int, int] = (255, 255, 255)
    outline_brightness: int = 255

    @property
    def width(self) -> int:
        return self.x1 - self.x0 + 1

    @property
    def height(self) -> int:
        return self.y1 - self.y0 + 1

    @property
    def has_outline(self) -> bool:
        return self.outline_size > 0

    def content_rect(self) -> "Segment":
        """This segment minus its outline ring — where content renders.

        The name is kept (widgets reference segments by name) and the
        returned copy carries no outline (drawing belongs to the segment).
        """
        s = self.outline_size
        if s == 0:
            return self
        return Segment(self.name, self.x0 + s, self.y0 + s,
                       self.x1 - s, self.y1 - s)

    def overlaps(self, other: "Segment") -> bool:
        """True if the two segments share at least one pixel.

        Sharing a border pixel counts as an overlap (settled rule).
        """
        return (
            self.x0 <= other.x1
            and other.x0 <= self.x1
            and self.y0 <= other.y1
            and other.y0 <= self.y1
        )

    def intersection(self, other: "Segment") -> "Segment | None":
        """The pixel region shared with another segment, or None."""
        if not self.overlaps(other):
            return None
        return Segment(
            name="",
            x0=max(self.x0, other.x0),
            y0=max(self.y0, other.y0),
            x1=min(self.x1, other.x1),
            y1=min(self.y1, other.y1),
        )


def format_pixel_range(seg: Segment) -> str:
    """Describe a region as used in error messages.

    Single rows/columns collapse to one value: "x 32, y 0-63".
    """
    x = str(seg.x0) if seg.x0 == seg.x1 else f"{seg.x0}-{seg.x1}"
    y = str(seg.y0) if seg.y0 == seg.y1 else f"{seg.y0}-{seg.y1}"
    return f"x {x}, y {y}"
