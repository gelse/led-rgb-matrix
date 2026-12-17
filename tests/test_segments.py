"""Tests for segment geometry (inclusive coordinates, overlap rules)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.segments import (  # noqa: E402
    Segment,
    format_pixel_range,
)


def test_dimensions():
    seg = Segment("a", 10, 5, 29, 24)
    assert seg.width == 20
    assert seg.height == 20


def test_single_pixel_segment_is_valid():
    seg = Segment("dot", 3, 3, 3, 3)
    assert seg.width == 1 and seg.height == 1


def test_disjoint_segments_do_not_overlap():
    a = Segment("a", 0, 0, 31, 63)
    b = Segment("b", 32, 0, 63, 63)
    assert not a.overlaps(b)
    assert a.intersection(b) is None


def test_shared_border_counts_as_overlap():
    """Side-by-side segments sharing column 32 overlap on that column."""
    a = Segment("a", 0, 0, 32, 63)
    b = Segment("b", 32, 0, 63, 63)
    assert a.overlaps(b)
    inter = a.intersection(b)
    assert (inter.x0, inter.y0, inter.x1, inter.y1) == (32, 0, 32, 63)


def test_corner_touch_shares_no_pixel():
    """Diagonally adjacent rectangles share no pixel -> no overlap."""
    a = Segment("a", 0, 0, 31, 31)
    b = Segment("b", 32, 32, 63, 63)
    assert not a.overlaps(b)


def test_contained_segment_overlaps():
    outer = Segment("outer", 0, 0, 63, 63)
    inner = Segment("inner", 10, 10, 20, 20)
    assert outer.overlaps(inner)
    inter = outer.intersection(inner)
    assert (inter.x0, inter.y0, inter.x1, inter.y1) == (10, 10, 20, 20)


def test_format_pixel_range():
    col = Segment("", 32, 0, 32, 63)
    assert format_pixel_range(col) == "x 32, y 0-63"
    block = Segment("", 30, 4, 34, 9)
    assert format_pixel_range(block) == "x 30-34, y 4-9"
    pixel = Segment("", 5, 5, 5, 5)
    assert format_pixel_range(pixel) == "x 5, y 5"


# ---------------------------------------------------------------------------
# Outline / content rect
# ---------------------------------------------------------------------------


def test_content_rect_without_outline_returns_self():
    seg = Segment("a", 0, 0, 63, 63)
    assert not seg.has_outline
    assert seg.content_rect() is seg


def test_content_rect_insets_by_outline_and_keeps_name():
    seg = Segment("a", 0, 0, 63, 63, outline_size=2)
    inner = seg.content_rect()
    assert inner.name == "a"
    assert (inner.x0, inner.y0, inner.x1, inner.y1) == (2, 2, 61, 61)
    assert inner.width == 60 and inner.height == 60
    assert inner.outline_size == 0  # drawing belongs to the full segment
    assert not inner.has_outline


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
