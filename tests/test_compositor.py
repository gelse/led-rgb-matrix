"""Tests for the compositor: paint utilities, blitting, frame assembly."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.compositor import (  # noqa: E402
    Compositor,
    blit_mono,
    interpolate_colour,
    save_ppm,
    scale_colour,
)
from led_matrix_ha_display.segments import Segment  # noqa: E402

FRAME_BYTES = 64 * 64 * 3


def pixel_at(frame: bytes, x: int, y: int) -> tuple[int, int, int]:
    i = (y * 64 + x) * 3
    return (frame[i], frame[i + 1], frame[i + 2])


# ---------------------------------------------------------------------------
# interpolate_colour (ported from the milestone 1 renderer)
# ---------------------------------------------------------------------------


def test_interpolate_colour_single():
    assert interpolate_colour([[255, 0, 0]], 0.5) == [255, 0, 0]


def test_interpolate_colour_empty():
    assert interpolate_colour([], 0.5) == [0, 0, 0]


def test_interpolate_colour_ends():
    colours = [[255, 0, 0], [0, 255, 0]]
    assert interpolate_colour(colours, 0.0) == [255, 0, 0]
    assert interpolate_colour(colours, 1.0) == [0, 255, 0]


def test_interpolate_colour_mid():
    colours = [[255, 0, 0], [0, 255, 0]]
    assert interpolate_colour(colours, 0.5) == [127, 127, 0]


# ---------------------------------------------------------------------------
# scale_colour
# ---------------------------------------------------------------------------


def test_scale_colour():
    assert scale_colour([0, 255, 128], 255) == (0, 255, 128)
    assert scale_colour([0, 255, 0], 0) == (0, 0, 0)
    r, g, b = scale_colour([0, 255, 0], 128)
    assert r == 0 and b == 0 and 100 <= g <= 160  # ~128


# ---------------------------------------------------------------------------
# blit_mono
# ---------------------------------------------------------------------------


def test_blit_mono_places_pixels():
    frame = bytearray(FRAME_BYTES)
    # 2x2 bitmap: top-left and bottom-right pixels set
    blit_mono(frame, 64, 64, (0b01, 0b10), 2, 10, 20, (1, 2, 3))
    assert pixel_at(bytes(frame), 10, 20) == (1, 2, 3)
    assert pixel_at(bytes(frame), 11, 21) == (1, 2, 3)
    assert pixel_at(bytes(frame), 11, 20) == (0, 0, 0)
    assert pixel_at(bytes(frame), 10, 21) == (0, 0, 0)


def test_blit_mono_clips_outside_pixels():
    frame = bytearray(FRAME_BYTES)
    blit_mono(frame, 64, 64, (0b11, 0b11), 2, -1, -1, (9, 9, 9))
    assert pixel_at(bytes(frame), 0, 0) == (9, 9, 9)   # in-frame part drawn
    blit_mono(frame, 64, 64, (0b11, 0b11), 2, 63, 63, (7, 7, 7))
    assert pixel_at(bytes(frame), 63, 63) == (7, 7, 7)  # corner fits
    assert pixel_at(bytes(frame), 63, 62) == (0, 0, 0)  # row/col past edge clipped


# ---------------------------------------------------------------------------
# Compositor.compose
# ---------------------------------------------------------------------------


class _FakeWidget:
    """Minimal widget stand-in: fixed segment, constant sub-frame."""

    def __init__(self, segment: Segment, rgb: tuple[int, int, int]) -> None:
        self.segment = segment
        n = segment.width * segment.height
        self._sub = bytes(rgb) * n

    def render(self, t: float) -> bytes:
        return self._sub


def test_compose_empty_is_black():
    frame = Compositor().compose([], 0.0)
    assert len(frame) == FRAME_BYTES
    assert frame == bytes(FRAME_BYTES)


def test_compose_places_subframe_at_offset():
    seg = Segment("q", 10, 20, 12, 21)  # 3x2
    frame = Compositor().compose([_FakeWidget(seg, (5, 6, 7))], 0.0)
    assert pixel_at(frame, 10, 20) == (5, 6, 7)
    assert pixel_at(frame, 12, 21) == (5, 6, 7)
    assert pixel_at(frame, 9, 20) == (0, 0, 0)   # outside the segment
    assert pixel_at(frame, 13, 21) == (0, 0, 0)
    assert pixel_at(frame, 10, 19) == (0, 0, 0)


def test_compose_two_segments_do_not_bleed():
    a = Segment("a", 0, 0, 31, 63)
    b = Segment("b", 32, 0, 63, 63)
    frame = Compositor().compose(
        [_FakeWidget(a, (10, 0, 0)), _FakeWidget(b, (0, 10, 0))], 0.0
    )
    assert pixel_at(frame, 31, 32) == (10, 0, 0)
    assert pixel_at(frame, 32, 32) == (0, 10, 0)


def test_save_ppm_wraps_raw_frame():
    frame = Compositor().compose([], 0.0)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.ppm"
        save_ppm(frame, str(path))
        data = path.read_bytes()
    assert data.startswith(b"P6\n64 64\n255\n")
    assert len(data) == len(b"P6\n64 64\n255\n") + FRAME_BYTES


# ---------------------------------------------------------------------------
# Segment outlines
# ---------------------------------------------------------------------------


def test_outline_drawn_on_widgetless_segment():
    seg = Segment("frame", 10, 10, 20, 20, outline_size=2)
    frame = Compositor(segments=[seg]).compose([], 0.0)
    assert pixel_at(frame, 10, 10) == (255, 255, 255)   # top-left ring
    assert pixel_at(frame, 11, 11) == (255, 255, 255)   # 2 px thick
    assert pixel_at(frame, 12, 12) == (0, 0, 0)         # interior stays black
    assert pixel_at(frame, 9, 10) == (0, 0, 0)          # outside untouched
    assert pixel_at(frame, 21, 20) == (0, 0, 0)


def test_outline_uses_configured_colour_and_brightness():
    seg = Segment("f", 0, 0, 10, 10, outline_size=1,
                  outline_colour=(255, 0, 0), outline_brightness=128)
    frame = Compositor(segments=[seg]).compose([], 0.0)
    assert pixel_at(frame, 0, 0) == (128, 0, 0)         # brightness-scaled
    assert pixel_at(frame, 5, 5) == (0, 0, 0)


def test_outline_does_not_touch_widget_content():
    seg = Segment("f", 0, 0, 9, 9, outline_size=2)
    widget = _FakeWidget(seg.content_rect(), (0, 0, 255))   # renders (2,2)-(7,7)
    frame = Compositor(segments=[seg]).compose([widget], 0.0)
    assert pixel_at(frame, 0, 0) == (255, 255, 255)      # ring
    assert pixel_at(frame, 2, 2) == (0, 0, 255)          # widget content kept
    assert pixel_at(frame, 7, 7) == (0, 0, 255)
    assert pixel_at(frame, 8, 8) == (255, 255, 255)      # bottom-right ring


def test_compositor_without_segments_draws_no_outline():
    frame = Compositor().compose([], 0.0)
    assert frame == bytes(FRAME_BYTES)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
