"""Tests for the reusable scrolling-text ticker."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.text import MonoBitmap  # noqa: E402
from led_matrix_ha_display.ticker import Ticker  # noqa: E402

FRAME_W = 64
FRAME_H = 8


def _bmp(width: int) -> MonoBitmap:
    """A width-wide, 7-rows-tall bitmap with ink in every column."""
    row = (1 << width) - 1
    return MonoBitmap(width, 7, (row,) * 7)


def _frame() -> bytearray:
    return bytearray(FRAME_W * FRAME_H * 3)


def _col_ink(frame: bytearray, x: int) -> bool:
    for y in range(FRAME_H):
        i = (y * FRAME_W + x) * 3
        if frame[i] or frame[i + 1] or frame[i + 2]:
            return True
    return False


def test_fits_is_not_scrolling():
    bmp = _bmp(20)
    ticker = Ticker(bmp, area_w=20)
    assert not ticker.scrolling
    assert ticker.offset(0.0) == 0
    assert ticker.offset(123.0) == 0


def test_overflow_scrolls():
    ticker = Ticker(_bmp(40), area_w=20)
    assert ticker.scrolling


def test_offset_wraps_within_cycle():
    ticker = Ticker(_bmp(40), area_w=20, gap=10)
    assert ticker.cycle == 50
    for t in (0.0, 0.5, 3.3, 99.0):
        assert 0 <= ticker.offset(t) < ticker.cycle


def test_offset_advances_and_is_periodic():
    ticker = Ticker(_bmp(40), area_w=20, speed=10.0, gap=10)  # cycle 50
    assert ticker.offset(0.0) == 0
    assert ticker.offset(0.5) == 5           # 0.5 s * 10 px/s
    period = 50 / 10.0                       # cycle / speed
    assert ticker.offset(1.0) == ticker.offset(1.0 + period)


def test_static_draw_places_text_at_x():
    ticker = Ticker(_bmp(20), area_w=30)
    frame = _frame()
    ticker.draw(frame, FRAME_W, FRAME_H, 5, 0, 0.0, (10, 20, 30))
    i = (0 * FRAME_W + 5) * 3
    assert tuple(frame[i:i + 3]) == (10, 20, 30)
    assert not _col_ink(frame, 25)  # beyond the 20px text at x=5


def test_scrolling_draw_covers_area_at_any_time():
    """Text stays visible in the area; a second copy exists beyond it."""
    ticker = Ticker(_bmp(40), area_w=20)
    frame = _frame()
    for t in (0.0, 0.7, 1.9, 4.2):
        frame[:] = b"\x00" * len(frame)
        ticker.draw(frame, FRAME_W, FRAME_H, 0, 0, t, (50, 50, 50))
        in_area = [x for x in range(20) if _col_ink(frame, x)]
        beyond = [x for x in range(20, FRAME_W) if _col_ink(frame, x)]
        assert in_area, f"no text visible in the area at t={t}"
        assert beyond, f"second copy missing at t={t}"


def test_scrolling_draw_moves_over_time():
    ticker = Ticker(_bmp(40), area_w=20)
    frames = []
    for t in (0.0, 1.0):
        frame = _frame()
        ticker.draw(frame, FRAME_W, FRAME_H, 0, 0, t, (50, 50, 50))
        frames.append(bytes(frame))
    assert frames[0] != frames[1]  # the text actually scrolled


def test_second_copy_beyond_area_does_not_crash():
    """The wrapped copy may start left of the frame — must clip, not raise."""
    ticker = Ticker(_bmp(40), area_w=20, gap=10)
    frame = _frame()
    ticker.draw(frame, FRAME_W, FRAME_H, 0, 0, 4.9, (50, 50, 50))
    assert any(frame)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
