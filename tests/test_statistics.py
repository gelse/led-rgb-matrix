"""Tests for the statistics widget: bucketing, history parsing, painting."""

import io
import json
import logging
import sys
import time
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.ha_client import HistoryResult, HomeAssistantClient, parse_history
from led_matrix_ha_display.segments import Segment
from led_matrix_ha_display.widgets import build_widgets, create_widget, iter_leaves
from led_matrix_ha_display.widgets.base import Widget
from led_matrix_ha_display.widgets.statistics import (DOT_PX, Statistics, bucket_series)

SEG = Segment("battery", 0, 0, 63, 63)
GREEN = (0, 255, 0)


def entity(entity_id="sensor.battery_capacity", name="Battery",
           **overrides) -> dict:
    entry = {"entity_id": entity_id, "name": name, "colour": [0, 255, 0],
             "min": 0, "max": 100, "display_legend": True}
    entry.update(overrides)
    return entry


def stats_cfg(**overrides) -> dict:
    cfg = {"type": "statistics", "segment": "battery",
           "entities": [entity()]}
    cfg.update(overrides)
    return cfg


def widget(**overrides) -> Statistics:
    return create_widget(stats_cfg(**overrides), SEG)


def history(widget_obj, specs) -> HistoryResult:
    """HistoryResult with one series anchored at the widget's window start.

    specs: [(window_fraction, value_or_None), ...] ascending.
    """
    now = time.time()
    win = widget_obj.window_seconds
    points = [(now - win + frac * win, value) for frac, value in specs]
    return HistoryResult("ok", {widget_obj.cfg["entities"][0]["entity_id"]:
                                points})


def frame_pixels(frame: bytes, frame_w: int = 64):
    """[(x, y, (r, g, b)), ...] for every non-black pixel."""
    out = []
    for i in range(0, len(frame), 3):
        rgb = (frame[i], frame[i + 1], frame[i + 2])
        if rgb != (0, 0, 0):
            p = i // 3
            out.append((p % frame_w, p // frame_w, rgb))
    return out


def count_colour(pixels, colour) -> int:
    return sum(1 for _, _, rgb in pixels if rgb == colour)


# ---------------------------------------------------------------------------
# bucket_series — time-weighted means (pure function)
# ---------------------------------------------------------------------------


def test_bucket_time_weighted_mean():
    # Window 0..60s in two 30s buckets; state 10 until t=20, then 30.
    means = bucket_series([(0, 10.0), (20, 30.0)], 0, 30, 2)
    assert abs(means[0] - (10 * 20 + 30 * 10) / 30) < 1e-9  # 16.667
    assert means[1] == 30.0


def test_bucket_hole_from_unknown_state():
    # Three 20s buckets: 0..15 = 10, 15..45 = unknown (None), 45.. = 20.
    means = bucket_series([(0, 10.0), (15, None), (45, 20.0)], 0, 20, 3)
    assert means[0] == 10.0        # only the covered part counts
    assert means[1] is None        # [20,40) is entirely a hole -> gap
    assert means[2] == 20.0        # [40,45) hole, [45,60) = 20


def test_bucket_leading_gap_is_none():
    # First state only appears at t=45; bucket 0 has no coverage.
    means = bucket_series([(45, 20.0)], 0, 30, 2)
    assert means[0] is None
    assert means[1] == 20.0


def test_bucket_last_state_holds_to_window_end():
    means = bucket_series([(0, 40.0)], 0, 30, 2)
    assert means == [40.0, 40.0]


def test_bucket_empty_points_all_none():
    assert bucket_series([], 0, 30, 4) == [None, None, None, None]


def test_bucket_state_starting_after_window_end():
    assert bucket_series([(1000, 5.0)], 0, 30, 2) == [None, None]


# ---------------------------------------------------------------------------
# parse_history
# ---------------------------------------------------------------------------


def test_parse_history_two_entities():
    payload = json.dumps([
        [{"entity_id": "sensor.a", "state": "1.5",
          "last_changed": "2026-12-10T10:00:00+00:00"},
         {"state": "unknown",
          "last_changed": "2026-12-10T10:05:00+00:00"}],
        [{"entity_id": "sensor.b", "state": "7",
          "last_changed": "2026-12-10T09:00:00+00:00"}],
    ]).encode()
    series = parse_history(payload)
    assert set(series) == {"sensor.a", "sensor.b"}
    assert series["sensor.a"][0][1] == 1.5
    assert series["sensor.a"][1][1] is None  # unknown -> hole
    assert series["sensor.b"][0][1] == 7.0


def test_parse_history_sorts_ascending():
    payload = json.dumps([[{"entity_id": "sensor.a", "state": "1",
                            "last_changed": "2026-12-10T11:00:00+00:00"},
                           {"state": "2",
                            "last_changed": "2026-12-10T10:00:00+00:00"}]
                          ]).encode()
    series = parse_history(payload)
    assert [v for _, v in series["sensor.a"]] == [2.0, 1.0]


def test_parse_history_rejects_garbage():
    for bad in (b"not json", b'{"not": "a list"}', b"[1, 2]"):
        try:
            parse_history(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for {bad!r}")


def test_parse_history_skips_entries_without_entity_id():
    payload = json.dumps([[{"state": "1",
                            "last_changed": "2026-12-10T10:00:00+00:00"}],
                          []]).encode()
    assert parse_history(payload) == {}


# ---------------------------------------------------------------------------
# get_history — URL building and error classification (mocked transport)
# ---------------------------------------------------------------------------


class _Resp:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._body


def _client() -> HomeAssistantClient:
    return HomeAssistantClient("http://homeassistant.local:8123", "tok")


def test_get_history_url_shape():
    body = json.dumps([[{"entity_id": "sensor.a", "state": "1",
                         "last_changed": "2026-12-10T10:00:00+00:00"}]
                       ]).encode()
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["url"] = req.full_url
        return _Resp(body)

    with mock.patch("led_matrix_ha_display.ha_client.urllib.request.urlopen", fake_urlopen):
        result = _client().get_history(["sensor.a", "sensor.b"], 86400)
    url = seen["url"]
    assert result.kind == "ok"
    assert "/api/history/period/" in url
    assert "filter_entity_id=sensor.a%2Csensor.b" in url
    assert "minimal_response=1" in url and "no_attributes=1" in url
    query = url.split("?", 1)[1]
    assert "+" not in query  # end_time must be percent-encoded, not raw


def test_get_history_http_error_is_error():
    fp = io.BytesIO(b'{"message": "Invalid end_time"}')

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request",
                                     None, fp)

    with mock.patch("led_matrix_ha_display.ha_client.urllib.request.urlopen", fake_urlopen):
        result = _client().get_history(["sensor.a"], 86400)
    assert result.kind == "error"
    assert "HTTP 400" in result.detail and "Invalid end_time" in result.detail


def test_get_history_unreachable_is_error():
    def fake_urlopen(req, timeout=None):
        raise urllib.error.URLError("no route to host")

    with mock.patch("led_matrix_ha_display.ha_client.urllib.request.urlopen", fake_urlopen):
        result = _client().get_history(["sensor.a"], 86400)
    assert result.kind == "error"
    assert "could not reach Home Assistant" in result.detail


def test_get_history_no_entities_makes_no_request():
    def fake_urlopen(req, timeout=None):
        raise AssertionError("must not be called")

    with mock.patch("led_matrix_ha_display.ha_client.urllib.request.urlopen", fake_urlopen):
        result = _client().get_history([], 86400)
    assert result.kind == "ok" and result.series == {}


# ---------------------------------------------------------------------------
# Widget wiring and defaults
# ---------------------------------------------------------------------------


def test_statistics_needs_history_simplebar_does_not():
    assert Statistics.NEEDS_HISTORY is True
    from led_matrix_ha_display.widgets.simplebar import Simplebar
    assert Simplebar.NEEDS_HISTORY is False
    assert Widget.NEEDS_HISTORY is False


def test_defaults():
    w = widget()
    assert w.period_seconds == 900          # 15min
    assert w.window_seconds == 86400        # 1day
    assert w.n_buckets == 96
    assert w.gridlines is True
    assert w.gridlines_brightness == 40
    assert w._state == "empty"


def test_explicit_period_vocabulary():
    w = widget(period="5min", period_to_show="1week",
               gridlines=False, gridlines_brightness=77)
    assert w.period_seconds == 300
    assert w.window_seconds == 7 * 24 * 3600
    assert w.n_buckets == 2016
    assert w.gridlines is False
    assert w.gridlines_brightness == 77


def test_entity_ranges_kept_per_series():
    w = widget(entities=[
        entity("sensor.a", "A", min=-50, max=50, colour=[1, 2, 3]),
        entity("sensor.b", "B", min=0, max=1, display_legend=False),
    ])
    assert [(e[0], e[1], e[2]) for e in w._series_cfg] == [
        ("sensor.a", -50, 50), ("sensor.b", 0, 1),
    ]
    assert len(w._legend) == 1  # only A has display_legend


# ---------------------------------------------------------------------------
# Legend
# ---------------------------------------------------------------------------


def test_legend_animates_when_it_does_not_fit():
    w = widget(entities=[entity(name="Battery capacity")])
    assert w._legend_scrolling is True
    assert w.wants_animation() is True


def test_legend_static_when_it_fits():
    w = widget(entities=[entity(name="A")])
    assert w._legend_scrolling is False
    assert w.wants_animation() is False


def test_no_legend_no_animation():
    w = widget(entities=[entity(display_legend=False)])
    assert w._legend == []
    assert w.wants_animation() is False


def test_static_legend_drawn_once():
    w = widget(entities=[entity(name="A")])
    assert w._legend_scrolling is False
    w.update_history(history(w, [(0.0, 0.0)]))
    pixels = frame_pixels(w.render(0.0))
    # Legend strip starts at row 56; the chart's min line sits at row 55.
    legend_green = [(x, y) for x, y, rgb in pixels
                    if y >= 56 and rgb == GREEN]
    assert len(legend_green) == DOT_PX * DOT_PX, legend_green
    assert max(x for x, _ in legend_green) < w._legend_cycle


def test_legend_dot_uses_series_colour_and_name_is_white():
    w = widget(entities=[entity(name="Battery capacity",
                                colour=[255, 60, 60])])
    w.update_history(history(w, [(0.0, 50.0)]))
    pixels = frame_pixels(w.render(0.0))  # t=0 -> offset 0 -> dot at x=0
    # Dot: 3x3 at x 0..2, y = chart_h+1+(7-3)//2 = 56+1+2 = 59..61
    assert any(xy == (0, 59) and rgb == (255, 60, 60)
               for xy, rgb in ((p[:2], p[2]) for p in pixels)), pixels
    assert count_colour(pixels, (255, 255, 255)) > 0  # name text


# ---------------------------------------------------------------------------
# Chart geometry
# ---------------------------------------------------------------------------


def test_legend_off_chart_uses_full_height():
    w = widget(entities=[entity(display_legend=False)])
    w.update_history(history(w, [(0.0, 0.0)]))  # value at min -> bottom row
    pixels = frame_pixels(w.render(0.0))
    assert any(y == 63 and rgb == GREEN for _, y, rgb in pixels), pixels


def test_legend_on_chart_stops_above_strip():
    w = widget()  # legend on -> chart_h = 56
    w.update_history(history(w, [(0.0, 0.0)]))  # min -> y = 55
    pixels = frame_pixels(w.render(0.0))
    assert any(y == 55 and rgb == GREEN for _, y, rgb in pixels), pixels
    # The line stops at the chart's bottom row — row 63 would only be
    # reachable with the legend off (the green legend dot sits at 59-61).
    assert not any(y == 63 and rgb == GREEN for _, y, rgb in pixels), pixels
    assert not any(56 <= y <= 58 and rgb == GREEN for _, y, rgb in pixels), pixels


def test_value_at_max_draws_top_row():
    w = widget(entities=[entity(display_legend=False)])
    w.update_history(history(w, [(0.0, 100.0)]))
    pixels = frame_pixels(w.render(0.0))
    assert any(y == 0 and rgb == GREEN for _, y, rgb in pixels), pixels


def test_value_above_max_clips_at_top():
    w = widget(entities=[entity(display_legend=False)])
    w.update_history(history(w, [(0.0, 150.0)]))
    pixels = frame_pixels(w.render(0.0))
    assert any(y == 0 and rgb == GREEN for _, y, rgb in pixels), pixels
    assert not any(y < 0 for _, y, _ in pixels)


def test_gap_column_is_black():
    w = widget(entities=[entity(display_legend=False)])
    # 50% for the first 40% of the window, a hole, then 50% again.
    w.update_history(history(w, [(0.0, 50.0), (0.4, None), (0.6, 50.0)]))
    frame = w.render(0.0)
    # y for 50% of 0..100 over 64 rows: 63 - round(0.5*63) = 31
    def px(x, y):
        i = (y * 64 + x) * 3
        return (frame[i], frame[i + 1], frame[i + 2])
    assert px(5, 31) == GREEN      # drawn before the hole
    assert px(32, 31) == (0, 0, 0) # the hole
    assert px(60, 31) == GREEN     # drawn after the hole


def test_lone_bucket_draws_single_pixel():
    w = widget(entities=[entity(display_legend=False)])
    now = time.time()
    points = [(now, 50.0)]
    w.update_history(HistoryResult(
        "ok", {"sensor.battery_capacity": points}))
    pixels = [p for p in frame_pixels(w.render(0.0)) if p[2] == GREEN]
    assert len(pixels) == 1, pixels
    assert pixels[0][0] == 63  # only the last bucket column has data


def test_gridlines_configurable():
    on = widget(gridlines_brightness=77)
    on.update_history(history(on, [(0.0, 50.0)]))
    assert count_colour(frame_pixels(on.render(0.0)), (77, 77, 77)) > 0

    off = widget(gridlines=False, gridlines_brightness=77)
    off.update_history(history(off, [(0.0, 50.0)]))
    assert count_colour(frame_pixels(off.render(0.0)), (77, 77, 77)) == 0


def test_large_window_downsamples_without_dying():
    w = widget(period="5min", period_to_show="1week",
               entities=[entity(display_legend=False)])
    w.update_history(history(w, [(0.0, 40.0), (0.5, None), (0.55, 40.0)]))
    pixels = frame_pixels(w.render(0.0))
    assert count_colour(pixels, GREEN) > 0


# ---------------------------------------------------------------------------
# Failure states (Q7)
# ---------------------------------------------------------------------------


def test_error_state_shows_cross():
    w = widget()
    w.update_history(HistoryResult("error", detail="boom"))
    assert w._state == "error"
    pixels = frame_pixels(w.render(0.0))
    assert count_colour(pixels, (255, 0, 0)) > 0


def test_empty_state_shows_question_mark():
    w = widget()
    w.update_history(HistoryResult("ok", {}))
    assert w._state == "empty"
    pixels = frame_pixels(w.render(0.0))
    assert count_colour(pixels, (255, 255, 255)) > 0


def test_partial_series_draws_what_exists():
    w = widget(entities=[entity("sensor.a", "A"),
                         entity("sensor.b", "B", display_legend=False)])
    now = time.time()
    w.update_history(HistoryResult(
        "ok", {"sensor.a": [(now - 60, 50.0)]}))
    assert w._state == "ok"
    assert w._missing == {"sensor.b"}
    assert count_colour(frame_pixels(w.render(0.0)), GREEN) > 0


def test_error_logs_once_then_recovery_logs():
    logger = logging.getLogger("led_matrix_ha_display.widgets.statistics")
    records = []

    class _Handler(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = _Handler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        w = widget()
        w.update_history(HistoryResult("error", detail="boom"))
        w.update_history(HistoryResult("error", detail="boom"))
        warnings = [r for r in records if r.levelno >= logging.WARNING]
        assert len(warnings) == 1, [r.getMessage() for r in records]
        assert "boom" in warnings[0].getMessage()

        w.update_history(history(w, [(0.0, 50.0)]))
        infos = [r for r in records if r.levelno == logging.INFO]
        assert any("history available again" in r.getMessage()
                   for r in infos), [r.getMessage() for r in records]
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)


def test_missing_series_logs_once_per_outage():
    logger = logging.getLogger("led_matrix_ha_display.widgets.statistics")
    records = []

    class _Handler(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = _Handler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        w = widget(entities=[entity("sensor.a", "A"),
                             entity("sensor.b", "B")])
        now = time.time()
        only_a = HistoryResult("ok", {"sensor.a": [(now - 60, 50.0)]})
        w.update_history(only_a)
        w.update_history(only_a)
        omissions = [r for r in records
                     if "omitting series" in r.getMessage()]
        assert len(omissions) == 1, [r.getMessage() for r in records]
        assert "sensor.b" in omissions[0].getMessage()

        both = HistoryResult("ok", {
            "sensor.a": [(now - 60, 50.0)],
            "sensor.b": [(now - 60, 50.0)],
        })
        w.update_history(both)
        recoveries = [r for r in records
                      if "data available again" in r.getMessage()]
        assert len(recoveries) == 1
        w.update_history(both)
        omissions = [r for r in records
                     if "omitting series" in r.getMessage()]
        assert len(omissions) == 1  # steady state: still just the one
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)


# ---------------------------------------------------------------------------
# Integration: slideshow child, compositor
# ---------------------------------------------------------------------------


def test_statistics_inside_slideshow_is_a_history_leaf():
    cfg = {"type": "slideshow", "segment": "battery", "duration": 5,
           "content": [stats_cfg()]}
    w = create_widget(cfg, SEG)
    leaves = list(iter_leaves(w, cfg))
    assert len(leaves) == 1
    leaf, leaf_cfg = leaves[0]
    assert isinstance(leaf, Statistics)
    assert leaf.NEEDS_HISTORY is True
    assert "entity" not in leaf_cfg  # never on the state-fetch path


def test_statistics_composes_into_full_frame():
    display_cfgs = [stats_cfg()]
    built = build_widgets(display_cfgs, [SEG])
    built[0].update_history(history(built[0], [(0.0, 60.0)]))
    from led_matrix_ha_display.compositor import Compositor
    frame = Compositor(segments=[SEG]).compose(built, 0.0)
    assert len(frame) == 64 * 64 * 3
    assert count_colour(frame_pixels(frame), GREEN) > 0
