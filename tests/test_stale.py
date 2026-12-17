"""Tests for the stale-while-error grace feature.

Validation of the optional `stale_after` key (default 120) and its
guard, the optional `stale_brightness` key (default 128, validated with
`_check_brightness`), the grace/expiry frames in the widget base class,
the expiry warning, and the statistics chart surviving a history error.

The clock is always patched through `widgets.base._now` — never
`time.monotonic`, which would leak process-wide.
"""

import logging
import sys
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from helpers import captured_logs  # noqa: E402
from led_matrix_ha_display.ha_client import EntityResult, HistoryResult  # noqa: E402
from led_matrix_ha_display.segments import Segment  # noqa: E402
from led_matrix_ha_display.validation import validate  # noqa: E402
from led_matrix_ha_display.widgets import build_widgets, create_widget  # noqa: E402
from led_matrix_ha_display.widgets import base as widgets_base  # noqa: E402

SEG = Segment("battery", 0, 0, 63, 63)
GOOD_GLOBAL = {"ha_url": "http://homeassistant.local:8123", "ha_token": "tok",
               "update_interval": 30,
               "led_matrix_driver_root": "/opt/rpi-rgb-led-matrix"}
EMPTY_DISPLAY = {"segments": [], "widgets": []}

GUARD_EXPLICIT = (
    'config/global.json → stale_after: 5 must exceed update_interval: 30 '
    'or the grace window can never appear — raise stale_after or lower '
    'update_interval (0 = disabled)'
)
GUARD_DEFAULT = (
    'config/global.json → stale_after: 120 (default) must exceed '
    'update_interval: 300 or the grace window can never appear — set '
    'stale_after explicitly above 300, or lower update_interval'
)

# Hint appended by validation to every stale_brightness problem.
BRIGHTNESS_HINT = "whole number 0-255; 128 ≈ 50 % of the frame"
# (value, _check_brightness message body) for rejected values.
BRIGHTNESS_INVALID = [
    (-1, "stale_brightness: -1 is outside the valid range 0-255"),
    (256, "stale_brightness: 256 is outside the valid range 0-255"),
    (1.5, "stale_brightness: 1.5 must be a whole number 0-255"),
    ("50", "stale_brightness: '50' must be a number 0-255"),
    (True, "stale_brightness: True must be a number 0-255"),
]


@contextmanager
def patched_now(start: float = 1000.0):
    """Rebind widgets.base._now to a clock the test drives by hand."""
    clock = {"now": start}
    original = widgets_base._now
    widgets_base._now = lambda: clock["now"]
    try:
        yield clock
    finally:
        widgets_base._now = original


def run_global(global_cfg: dict):
    settings, segments, widgets, problems = validate(
        dict(global_cfg), EMPTY_DISPLAY)
    return settings, [p.format() for p in problems]


def widget_cfg(**overrides) -> dict:
    cfg = {"type": "simplebar", "segment": "battery", "entity": "sensor.x",
           "min": 0, "max": 100}
    cfg.update(overrides)
    return cfg


def make_widget(stale_after: float = 120.0,
                stale_brightness: float = 128.0, **overrides):
    return create_widget(widget_cfg(**overrides), SEG,
                         stale_after=stale_after,
                         stale_brightness=stale_brightness)


def stats_cfg(**overrides) -> dict:
    cfg = {"type": "statistics", "segment": "battery",
           "entities": [{"entity_id": "sensor.battery_capacity",
                         "name": "Battery", "colour": [0, 255, 0],
                         "min": 0, "max": 100, "display_legend": True}]}
    cfg.update(overrides)
    return cfg


def ok(value: float = 73.0) -> EntityResult:
    return EntityResult("ok", value=value, unit="%")


def error(detail: str = "connection refused") -> EntityResult:
    return EntityResult("error", detail=detail)


def dim(frame: bytes) -> bytes:
    # Default stale_brightness 128 ≈ the old fixed byte // 2.
    return bytes(b * 128 // 255 for b in frame)


def history(widget_obj, value: float) -> HistoryResult:
    """Ok history result with data across the widget's window."""
    now = time.time()
    window = widget_obj.window_seconds
    points = [(now - window + frac * window, value) for frac in (0.0, 0.5)]
    return HistoryResult(
        "ok", {widget_obj.cfg["entities"][0]["entity_id"]: points})


def expired_messages(records) -> list[str]:
    return [r.getMessage() for r in records
            if "stale value expired" in r.getMessage()]


# ---------------------------------------------------------------------------
# Validation: optional key with default 120
# ---------------------------------------------------------------------------


def test_stale_after_absent_defaults_to_120():
    settings, problems = run_global(GOOD_GLOBAL)
    assert problems == []
    assert settings.stale_after == 120.0


def test_stale_after_valid_values():
    for value in (0, 120):
        settings, problems = run_global(
            {**GOOD_GLOBAL, "stale_after": value})
        assert problems == [], value
        assert settings.stale_after == float(value)


def test_stale_after_rejects_bad_values():
    for value in ("5", True, -1, 1.5):
        settings, problems = run_global(
            {**GOOD_GLOBAL, "stale_after": value})
        assert settings is None, value
        assert any("stale_after" in m for m in problems), value


# ---------------------------------------------------------------------------
# Validation: optional stale_brightness key with default 128
# ---------------------------------------------------------------------------


def test_stale_brightness_absent_defaults_to_128():
    settings, problems = run_global(GOOD_GLOBAL)
    assert problems == []
    assert settings.stale_brightness == 128.0


def test_stale_brightness_valid_values():
    for value in (0, 64, 255):
        settings, problems = run_global(
            {**GOOD_GLOBAL, "stale_brightness": value})
        assert problems == [], value
        assert settings.stale_brightness == float(value)


def test_stale_brightness_rejects_bad_values_with_exact_messages():
    for value, message in BRIGHTNESS_INVALID:
        settings, problems = run_global(
            {**GOOD_GLOBAL, "stale_brightness": value})
        assert settings is None, value
        assert problems == [
            f"config/global.json → {message} — {BRIGHTNESS_HINT}"
        ], value


# ---------------------------------------------------------------------------
# Guard: the grace window must exceed update_interval
# ---------------------------------------------------------------------------


def test_guard_rejects_window_within_interval():
    settings, problems = run_global({**GOOD_GLOBAL, "stale_after": 5})
    assert settings is None
    assert problems == [GUARD_EXPLICIT]


def test_guard_applies_to_the_default_value():
    settings, problems = run_global(
        {**GOOD_GLOBAL, "update_interval": 300})
    assert settings is None
    assert problems == [GUARD_DEFAULT]


def test_guard_exempt_and_passing_cases():
    # explicit 0 disables grace — exempt even at a short interval
    settings, problems = run_global(
        {**GOOD_GLOBAL, "stale_after": 0, "update_interval": 30})
    assert settings is not None and problems == []
    # a window longer than the cadence passes
    settings, problems = run_global({**GOOD_GLOBAL, "stale_after": 60})
    assert settings is not None and problems == []
    # absent key: default 120 > 30 passes
    settings, problems = run_global(dict(GOOD_GLOBAL))
    assert settings is not None and problems == []


# ---------------------------------------------------------------------------
# Grace frames, expiry, animation
# ---------------------------------------------------------------------------


def test_grace_frame_is_the_ok_frame_scaled():
    with patched_now() as clock:
        w = make_widget()
        w.update(ok())
        good = w.render(0.0)
        w.update(error())
        assert w.render(0.0) == dim(good)
        # still inside the window a moment later
        clock["now"] += 119
        assert w.render(0.0) == dim(good)


def test_stale_brightness_zero_paints_black_during_grace():
    with patched_now():
        w = make_widget(stale_brightness=0.0)
        w.update(ok())
        good = w.render(0.0)
        w.update(error())
        assert good != bytes(len(good))  # the ok frame itself is not black
        assert w.render(0.0) == bytes(len(good))


def test_stale_brightness_64_scales_the_grace_frame():
    with patched_now():
        w = make_widget(stale_brightness=64.0)
        w.update(ok())
        good = w.render(0.0)
        w.update(error())
        assert w.render(0.0) == bytes(b * 64 // 255 for b in good)


def test_stale_brightness_255_keeps_the_grace_frame_identical():
    with patched_now():
        w = make_widget(stale_brightness=255.0)
        w.update(ok())
        good = w.render(0.0)
        w.update(error())
        assert w.render(0.0) == good


def test_expiry_shows_the_plain_error_frame():
    with patched_now() as clock:
        w = make_widget()
        w.update(ok())
        good = w.render(0.0)
        w.update(error())
        grace = w.render(0.0)
        clock["now"] += 120  # age == stale_after → expired
        expired = w.render(0.0)
        never_ok = make_widget()
        never_ok.update(error())
        assert expired == never_ok.render(0.0)
        assert expired != grace
        assert expired != dim(good)


def test_wants_animation_tracks_the_grace_state():
    with patched_now() as clock:
        w = make_widget()
        w.update(ok())
        assert w.wants_animation() is False
        w.update(error())
        assert w.wants_animation() is True
        clock["now"] += 120
        assert w.wants_animation() is False


def test_wants_animation_stays_false_when_disabled():
    with patched_now() as clock:
        w = make_widget(stale_after=0.0)
        w.update(ok())
        assert w.wants_animation() is False
        w.update(error())
        assert w.wants_animation() is False
        clock["now"] += 10_000
        assert w.wants_animation() is False


def test_expiry_warning_logged_once_per_outage():
    with patched_now() as clock, captured_logs("led_matrix_ha_display.widgets.base") as records:
        w = make_widget()
        w.update(ok())
        w.render(0.0)
        w.update(error())
        w.render(0.0)              # grace: no warning yet
        clock["now"] += 120
        w.render(0.0)              # expiry: one warning
        w.render(0.0)              # still one
        assert expired_messages(records) == [
            'segment "battery" (sensor.x): stale value expired after 120s '
            '— showing error'
        ]
        # recovery clears the flag, a second outage logs again
        clock["now"] += 1
        w.update(ok())
        w.render(0.0)
        w.update(error())
        clock["now"] += 120
        w.render(0.0)
        assert len(expired_messages(records)) == 2


def test_stale_after_zero_paints_the_error_immediately():
    with patched_now() as clock, captured_logs("led_matrix_ha_display.widgets.base") as records:
        w = make_widget(stale_after=0.0)
        w.update(ok())
        good = w.render(0.0)
        w.update(error())
        frame = w.render(0.0)
        never_ok = make_widget(stale_after=0.0)
        never_ok.update(error())
        assert frame == never_ok.render(0.0)
        assert frame != dim(good)
        clock["now"] += 10_000
        assert w.render(0.0) == never_ok.render(0.0)
        assert expired_messages(records) == []


def test_stale_after_reaches_container_children():
    cfg = {"type": "slideshow", "segment": "battery",
           "content": [widget_cfg()]}
    [slideshow] = build_widgets([cfg], [SEG], stale_after=90.0)
    assert slideshow.stale_after == 90.0
    assert slideshow.children[0].stale_after == 90.0
    [direct] = build_widgets([cfg], [SEG])
    assert direct.stale_after == 0.0
    assert direct.children[0].stale_after == 0.0


def test_stale_brightness_reaches_container_children():
    cfg = {"type": "slideshow", "segment": "battery",
           "content": [widget_cfg()]}
    [slideshow] = build_widgets([cfg], [SEG], stale_after=90.0,
                                stale_brightness=64.0)
    assert slideshow.stale_brightness == 64.0
    assert slideshow.children[0].stale_brightness == 64.0
    [direct] = build_widgets([cfg], [SEG])
    assert direct.stale_brightness == 128.0
    assert direct.children[0].stale_brightness == 128.0


# ---------------------------------------------------------------------------
# Statistics: history errors get the same clock, dim and expiry
# ---------------------------------------------------------------------------


def test_statistics_history_error_renders_dimmed_last_chart():
    with patched_now() as clock:
        w = create_widget(stats_cfg(), SEG, stale_after=120.0)
        good = history(w, 60.0)
        w.update_history(good)
        w.result = good          # sync sets the gate baseline
        chart = w.render(0.0)
        bad = HistoryResult("error", detail="history unreachable")
        w.update_history(bad)
        w.result = bad
        assert w.render(0.0) == dim(chart)
        clock["now"] += 120
        plain = create_widget(stats_cfg(), SEG, stale_after=0.0)
        plain.update_history(bad)
        plain.result = bad
        assert w.render(0.0) == plain.render(0.0)


def test_statistics_empty_window_stays_the_unusable_sprite():
    with patched_now():
        empty = HistoryResult("ok", {})
        w = create_widget(stats_cfg(), SEG, stale_after=120.0)
        w.update_history(empty)
        w.result = empty
        frame = w.render(0.0)
        plain = create_widget(stats_cfg(), SEG, stale_after=0.0)
        plain.update_history(empty)
        plain.result = empty
        assert frame == plain.render(0.0)


def test_statistics_expiry_warning_names_the_segment_only():
    with patched_now() as clock, captured_logs("led_matrix_ha_display.widgets.base") as records:
        w = create_widget(stats_cfg(), SEG, stale_after=120.0)
        good = history(w, 60.0)
        w.update_history(good)
        w.result = good
        w.render(0.0)
        bad = HistoryResult("error", detail="history unreachable")
        w.update_history(bad)
        w.result = bad
        clock["now"] += 120
        w.render(0.0)
        assert expired_messages(records) == [
            'segment "battery": stale value expired after 120s — showing error'
        ]


def test_statistics_wants_animation_during_grace():
    with patched_now() as clock:
        w = create_widget(stats_cfg(), SEG, stale_after=120.0)
        good = history(w, 60.0)
        w.update_history(good)
        w.result = good
        baseline = w.wants_animation()
        bad = HistoryResult("error", detail="history unreachable")
        w.update_history(bad)
        w.result = bad
        assert w.wants_animation() is True
        clock["now"] += 120
        # expiry drops the grace clause; the marquee reason is unchanged
        assert w.wants_animation() == baseline
