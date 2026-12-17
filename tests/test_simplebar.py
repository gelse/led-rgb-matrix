"""Tests for the simplebar widget: golden frames, layout, text, sprites."""

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.compositor import Compositor  # noqa: E402
from led_matrix_ha_display.ha_client import EntityResult  # noqa: E402
from led_matrix_ha_display.segments import Segment  # noqa: E402
from led_matrix_ha_display.widgets import build_widgets, create_widget  # noqa: E402

FRAME_BYTES = 64 * 64 * 3

# SHA-256 of the milestone 1 look: every case below was verified byte-identical
# to the legacy renderer.render_bar() output before that renderer was retired.
GOLDEN = {
    "defaults_73": "87665b25af5e43a41a2555d3fda5c63f286c5254a4e27db6f96c593e75aad2eb",
    "migrated_73": "87665b25af5e43a41a2555d3fda5c63f286c5254a4e27db6f96c593e75aad2eb",
    "red_nooutline_100": "5921876ca2cf5dc102ae7a25bffabe8db33918354d2e348406dce92201a8dc4d",
    "tricolour_55": "680485c6c31f2fd493f26b3b79792d3c762bb6610677b7e9a57430dfa9207989",
    "negrange_-10": "40c298eb0576edc950805bda01986edf558ce029ab545d3c121830f1d8320fba",
    "migrated_0": "2c2e853c593479e9110e418a48574bbe2d25ce06c779c7e54aa14f921cc6e422",
    "migrated_100": "680d4785e8f4b83a78390fd51ff6c2347fb0c0828277a6a04568cc3f4569789b",
    "showvalue_73_static": "7d16d3ebdf81e21a33e262fa5c48ac9560421e7a84a9124879c2f8c6b51f9a74",
}

SEG = Segment("battery", 0, 0, 63, 63)


def widget_cfg(**overrides):
    cfg = {"type": "simplebar", "segment": "battery", "entity": "sensor.x",
           "min": 0, "max": 100}
    cfg.update(overrides)
    return cfg


def make_widget(**overrides):
    return create_widget(widget_cfg(**overrides), SEG)


def ok(value, unit="%"):
    return EntityResult("ok", value=value, unit=unit)


def pixel_at(frame: bytes, x: int, y: int) -> tuple[int, int, int]:
    i = (y * 64 + x) * 3
    return (frame[i], frame[i + 1], frame[i + 2])


def sha(frame: bytes) -> str:
    return hashlib.sha256(frame).hexdigest()


# ---------------------------------------------------------------------------
# Golden frames: the milestone 1 look must not change
# ---------------------------------------------------------------------------

GOLDEN_CASES = [
    ("defaults_73", {}, 73),
    ("migrated_73", dict(colour=[0, 255, 0], outline=True, brightness=200,
                         brightness_gradient=[100, 150, 200]), 73),
    ("red_nooutline_100", dict(colour=[255, 0, 0], outline=False,
                               brightness=128, brightness_gradient=[]), 100),
    ("tricolour_55", dict(colour_gradient=[[255, 0, 0], [0, 255, 0],
                                        [0, 0, 255]],
                         outline=True, brightness=255,
                         brightness_gradient=[50, 200]), 55),
    ("negrange_-10", dict(min=-20, max=40, colour=[0, 128, 255], outline=True,
                          brightness=200, brightness_gradient=[]), -10),
    ("migrated_0", dict(colour=[0, 255, 0], outline=True, brightness=200,
                        brightness_gradient=[100, 150, 200]), 0),
    ("migrated_100", dict(colour=[0, 255, 0], outline=True, brightness=200,
                          brightness_gradient=[100, 150, 200]), 100),
]


def test_golden_frames():
    comp = Compositor()
    for name, overrides, value in GOLDEN_CASES:
        w = make_widget(**overrides)
        w.update(ok(value))
        frame = comp.compose([w], 0.0)
        assert len(frame) == FRAME_BYTES
        assert not frame.startswith(b"P6")
        assert sha(frame) == GOLDEN[name], f"golden mismatch: {name}"


def test_show_value_static_golden():
    w = make_widget(show_value=True, colour=[0, 255, 0], outline=True,
                    brightness=200, brightness_gradient=[100, 150, 200])
    w.update(ok(73))
    frame = Compositor().compose([w], 0.0)
    assert sha(frame) == GOLDEN["showvalue_73_static"]


def test_out_of_range_values_clamp_to_full_bar():
    comp = Compositor()
    w = make_widget(colour=[0, 255, 0], outline=True, brightness=200,
                    brightness_gradient=[100, 150, 200])
    w.update(ok(150))
    over = comp.compose([w], 0.0)
    w.update(ok(100))
    at_max = comp.compose([w], 0.0)
    assert over == at_max


def test_negative_values_clamp_to_empty_bar():
    comp = Compositor()
    w = make_widget(min=0, max=100, outline=False, colour=[0, 255, 0])
    w.update(ok(-10))
    under = comp.compose([w], 0.0)
    w.update(ok(0))
    at_min = comp.compose([w], 0.0)
    assert under == at_min


# ---------------------------------------------------------------------------
# Paint semantics (ported from the milestone 1 renderer tests)
# ---------------------------------------------------------------------------

BAR_LEFT, BAR_RIGHT, BAR_TOP, BAR_BOTTOM = 4, 60, 16, 48


def test_no_text_layout_matches_legacy_bar():
    w = make_widget(colour=[0, 255, 0], outline=False, brightness=255)
    assert w._layout(64, 64, 0) == (BAR_LEFT, BAR_RIGHT, BAR_TOP, BAR_BOTTOM)


def test_half_fill():
    w = make_widget(colour=[0, 255, 0], outline=False, brightness=255,
                    brightness_gradient=[])
    w.update(ok(50))
    frame = Compositor().compose([w], 0.0)
    bar_width = BAR_RIGHT - BAR_LEFT
    half = BAR_LEFT + bar_width // 2
    y = (BAR_TOP + BAR_BOTTOM) // 2
    assert pixel_at(frame, BAR_LEFT + 1, y) == (0, 255, 0)   # filled
    assert pixel_at(frame, half + 2, y) == (0, 0, 0)         # past fill
    assert pixel_at(frame, 63, 0) == (0, 0, 0)               # outside bar


def test_full_fill():
    w = make_widget(colour=[0, 255, 0], outline=False, brightness=255,
                    brightness_gradient=[])
    w.update(ok(100))
    frame = Compositor().compose([w], 0.0)
    assert pixel_at(frame, 59, 32) == (0, 255, 0)


def test_zero_fill_is_black():
    w = make_widget(colour=[0, 255, 0], outline=False)
    w.update(ok(0))
    frame = Compositor().compose([w], 0.0)
    assert pixel_at(frame, 30, 32) == (0, 0, 0)


def test_brightness_scales_colour():
    full = make_widget(colour=[0, 255, 0], outline=False, brightness=255,
                       brightness_gradient=[])
    full.update(ok(100))
    half = make_widget(colour=[0, 255, 0], outline=False, brightness=128,
                       brightness_gradient=[])
    half.update(ok(100))
    comp = Compositor()
    assert pixel_at(comp.compose([full], 0.0), 30, 32) == (0, 255, 0)
    r, g, b = pixel_at(comp.compose([half], 0.0), 30, 32)
    assert r == 0 and b == 0 and 100 <= g <= 160


def test_colour_gradient_spans_bar():
    w = make_widget(colour_gradient=[[255, 0, 0], [0, 255, 0], [0, 0, 255]],
                    outline=False, brightness=255)
    w.update(ok(100))
    frame = Compositor().compose([w], 0.0)
    left = pixel_at(frame, BAR_LEFT, 32)
    right = pixel_at(frame, 59, 32)
    assert left[0] > left[2]    # red dominant at start
    assert right[2] > right[0]  # blue dominant at end


def test_outline_drawn_over_fill():
    w = make_widget(outline=True, brightness=255, colour=[0, 255, 0])
    w.update(ok(100))
    frame = Compositor().compose([w], 0.0)
    assert pixel_at(frame, BAR_LEFT, BAR_TOP) == (255, 255, 255)  # corner
    w.update(ok(0))
    frame = Compositor().compose([w], 0.0)
    assert pixel_at(frame, BAR_LEFT, BAR_TOP) == (255, 255, 255)  # empty too
    assert pixel_at(frame, 30, 32) == (0, 0, 0)                   # interior


# ---------------------------------------------------------------------------
# show_value text
# ---------------------------------------------------------------------------


def test_text_sits_above_the_bar():
    w = make_widget(show_value=True)
    w.update(ok(73))
    frame = Compositor().compose([w], 0.0)
    text_rows = [y for y in range(0, 8)
                 if any(pixel_at(frame, x, y) != (0, 0, 0) for x in range(64))]
    gap_rows = [y for y in range(8, 22)
                if any(pixel_at(frame, x, y) != (0, 0, 0) for x in range(64))]
    assert text_rows, "no text drawn"
    assert not gap_rows, "bar band intrudes into the text gap"


def test_tiny_segment_drops_text_but_keeps_bar():
    tiny = Segment("tiny", 0, 0, 63, 4)  # 5 rows tall
    w = create_widget(widget_cfg(show_value=True), tiny)
    w.update(ok(73))
    frame = w.render(0.0)
    assert len(frame) == 64 * 5 * 3
    # Bar still present: outline row at y=1, bottom outline at y=4
    i = (1 * 64 + 4) * 3
    assert frame[i:i + 3] == bytes((255, 255, 255))


def test_animation_ownership():
    full = make_widget(show_value=False)
    full.update(ok(73))
    assert not full.wants_animation()

    with_text = make_widget(show_value=True)
    with_text.update(ok(73))
    assert not with_text.wants_animation()  # "73%" fits the 64px text line

    narrow_seg = Segment("n", 0, 0, 19, 63)
    narrow = create_widget(widget_cfg(show_value=True), narrow_seg)
    narrow.update(ok(12.4, "°C"))
    assert narrow.wants_animation()  # 12.4°C scrolls in a 20px segment

    error = make_widget(show_value=True)
    error.update(EntityResult("error", detail="timeout"))
    assert not error.wants_animation()  # static sprites


# ---------------------------------------------------------------------------
# Error / unusable sprites
# ---------------------------------------------------------------------------


def test_error_sprite_is_a_cross():
    w = make_widget(colour=[0, 255, 0])
    w.update(EntityResult("error", detail="connection refused"))
    frame = Compositor().compose([w], 0.0)
    # Sprite colour honors the widget brightness (default 200).
    assert pixel_at(frame, 0, 0) == (200, 0, 0)      # arm reaches the corner
    assert pixel_at(frame, 63, 63) == (200, 0, 0)    # and the opposite one
    assert pixel_at(frame, 32, 32) == (200, 0, 0)    # centre
    assert pixel_at(frame, 63, 0) == (200, 0, 0)     # anti-diagonal arm
    assert pixel_at(frame, 32, 0) == (0, 0, 0)       # no arm at top middle
    assert not w.wants_animation()


def test_unusable_sprite_is_a_question_mark():
    w = make_widget(colour=[0, 255, 0])
    w.update(EntityResult("unusable", detail="404"))
    frame = Compositor().compose([w], 0.0)
    ink = sum(1 for y in range(64) for x in range(64)
              if pixel_at(frame, x, y) != (0, 0, 0))
    assert ink > 50                 # a visible glyph
    # White (brightness-scaled), not red: the two failure kinds differ.
    whites = sum(1 for y in range(64) for x in range(64)
                 if pixel_at(frame, x, y) == (200, 200, 200))
    assert whites > 10
    reds = sum(1 for y in range(64) for x in range(64)
               if pixel_at(frame, x, y) == (255, 0, 0))
    assert reds == 0


def test_error_recovers_to_bar():
    w = make_widget(colour=[0, 255, 0], outline=False, brightness=255,
                    brightness_gradient=[])
    w.update(EntityResult("error", detail="boom"))
    bad = Compositor().compose([w], 0.0)
    assert pixel_at(bad, 32, 32) == (255, 0, 0)     # cross (full brightness)
    w.update(ok(100))
    good = Compositor().compose([w], 0.0)
    assert pixel_at(good, 32, 32) == (0, 255, 0)     # back to the bar


# ---------------------------------------------------------------------------
# Caching / repaint
# ---------------------------------------------------------------------------


def test_static_widget_caches_its_frame():
    w = make_widget(show_value=False)
    w.update(ok(73))
    frame1 = w.render(1.0)
    frame2 = w.render(99.0)
    assert frame1 is frame2          # no repaint without a data change
    w.update(ok(90))                 # 73 -> 90 changes the fill width
    frame3 = w.render(99.0)
    assert frame3 is not frame1
    assert sha(frame3) != sha(frame1)


def test_animating_widget_repaints():
    seg = Segment("n", 0, 0, 19, 63)
    w = create_widget(widget_cfg(show_value=True), seg)
    w.update(ok(12.4, "°C"))
    assert sha(w.render(0.0)) != sha(w.render(1.0))


def test_subframe_size_follows_segment():
    seg = Segment("narrow", 10, 0, 29, 63)  # 20x64
    w = create_widget(widget_cfg(), seg)
    w.update(ok(50))
    frame = w.render(0.0)
    assert len(frame) == 20 * 64 * 3


def test_build_widgets_renders_in_content_rect():
    seg = Segment("battery", 0, 0, 63, 63, outline_size=3)
    [widget] = build_widgets([widget_cfg()], [seg])
    assert widget.segment.name == "battery"
    assert (widget.segment.x0, widget.segment.y0,
            widget.segment.x1, widget.segment.y1) == (3, 3, 60, 60)


def test_build_widgets_without_outline_is_untouched():
    seg = Segment("battery", 0, 0, 63, 63)
    [widget] = build_widgets([widget_cfg()], [seg])
    assert widget.segment is seg


# ---------------------------------------------------------------------------
# orientation: vertical fill grows bottom -> top
# ---------------------------------------------------------------------------


def test_vertical_fill_grows_bottom_to_top():
    comp = Compositor()
    w = make_widget(orientation="vertical", colour=[0, 255, 0],
                    outline=False, brightness=255, brightness_gradient=[])
    w.update(ok(0))
    empty = comp.compose([w], 0.0)
    assert pixel_at(empty, 30, 32) == (0, 0, 0)   # nothing filled at 0
    w.update(ok(100))
    full = comp.compose([w], 0.0)
    assert pixel_at(full, 30, 32) == (0, 255, 0)   # band filled at max
    assert pixel_at(full, 30, 5) == (0, 255, 0)     # near top of band
    assert pixel_at(full, 30, 58) == (0, 255, 0)    # near bottom of band


def test_vertical_partial_fill_is_bottom_aligned():
    comp = Compositor()
    w = make_widget(orientation="vertical", colour=[0, 255, 0],
                    outline=False, brightness=255, brightness_gradient=[])
    w.update(ok(50))
    frame = comp.compose([w], 0.0)
    assert pixel_at(frame, 30, 50) == (0, 255, 0)   # lower part filled
    assert pixel_at(frame, 30, 10) == (0, 0, 0)     # upper part empty


def test_vertical_layout_uses_middle_half_width():
    w = make_widget(orientation="vertical", outline=False)
    left, right, top, bottom = w._layout(64, 64, 0)
    assert left == 16 and right == 48   # middle 50% of a 64-wide segment


def test_background_colour_fills_bar_band():
    comp = Compositor()
    w = make_widget(colour=[0, 255, 0], outline=False, brightness=255,
                    brightness_gradient=[],
                    background={"colour": [40, 40, 40], "brightness": 200})
    w.update(ok(0))   # no fill, but the background band still shows
    frame = comp.compose([w], 0.0)
    assert pixel_at(frame, 30, 32) == (31, 31, 31)   # 40*200//255 = 31
    assert pixel_at(frame, 5, 5) == (0, 0, 0)        # outside band: black


def test_background_invisible_by_default():
    comp = Compositor()
    w = make_widget(colour=[0, 255, 0], outline=False, brightness=255,
                    brightness_gradient=[])
    w.update(ok(0))
    frame = comp.compose([w], 0.0)
    assert pixel_at(frame, 30, 32) == (0, 0, 0)   # no background band
    w.update(ok(100))
    frame = comp.compose([w], 0.0)
    assert pixel_at(frame, 30, 32) == (0, 255, 0)   # fill still works


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
