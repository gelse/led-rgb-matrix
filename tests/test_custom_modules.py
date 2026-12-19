"""Tests for the shipped custom-widget test modules and example config."""

import logging
import os
import sys
from contextlib import contextmanager
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))

from helpers import FakeClient, captured_logs  # noqa: E402
from led_matrix_ha_display.config import load_display_config  # noqa: E402
from led_matrix_ha_display.custom import CustomHub  # noqa: E402
from led_matrix_ha_display.fetcher import Fetcher, build_fetch_plan  # noqa: E402
from led_matrix_ha_display.ha_client import ForecastDay, ForecastResult  # noqa: E402
from led_matrix_ha_display.segments import Segment  # noqa: E402
from led_matrix_ha_display.store import InMemoryStore  # noqa: E402
from led_matrix_ha_display.sync import sync_widgets  # noqa: E402
from led_matrix_ha_display.text import (  # noqa: E402
    DRIVER_SUBMODULE_PATH,
    configure_font,
)
from led_matrix_ha_display.validation import validate  # noqa: E402
from led_matrix_ha_display.widgets import (  # noqa: E402
    CustomWidgetBuildError,
    build_widgets,
)

GOOD_GLOBAL = {"ha_url": "http://homeassistant.local:8123",
               "ha_token": "tok", "update_interval": 30}
REPO_CONFIG = PROJECT / "config"
FULL_SEG = Segment("main", 0, 0, 63, 63)

configure_font(PROJECT / DRIVER_SUBMODULE_PATH)


@contextmanager
def project_cwd():
    old = Path.cwd()
    os.chdir(PROJECT)
    try:
        yield
    finally:
        os.chdir(old)


def radar_cfg(**overrides):
    cfg = {"type": "custom", "segment": "main",
           "source": "widgets/color_radar.py", "class": "ColorRadar"}
    cfg.update(overrides)
    return cfg


def weather_cfg(**overrides):
    params = {"entity_id": "weather.home", "days": 5}
    params.update(overrides.pop("params", {}))
    cfg = {"type": "custom", "segment": "main",
           "source": "widgets/weather.py", "class": "Weather",
           "params": params}
    cfg.update(overrides)
    return cfg


def built(cfg, **kwargs):
    return build_widgets([cfg], [FULL_SEG], custom_hub=CustomHub(), **kwargs)[0]


def forecast_result(days):
    return ForecastResult("ok", days=tuple(days))


def sample_days(count=5):
    pool = [
        ForecastDay("2026-12-20", "sunny", 22.4, 12.0, 0.0),
        ForecastDay("2026-12-21", "rainy", 15.0, 8.0, 2.5),
        ForecastDay("2026-12-22", "snowy", -3.2, -8.0, 4.0),
        ForecastDay("2026-12-23", "cloudy", 10.0, 5.0, 0.4),
        ForecastDay("2026-12-24", "lightning-rainy", 18.0, 11.0, 1.2),
    ]
    return pool[:count]


# ---------------------------------------------------------------------------
# Example config
# ---------------------------------------------------------------------------


def test_example_config_is_full_matrix_slideshow_of_test_modules():
    raw = load_display_config(REPO_CONFIG / "display.json.example")
    _, segments, widgets, problems = validate(dict(GOOD_GLOBAL), raw)
    assert problems == [], [p.format() for p in problems]
    assert len(segments) == 1
    seg = segments[0]
    assert (seg.x0, seg.y0, seg.x1, seg.y1) == (0, 0, 63, 63)
    assert seg.outline_size == 0
    assert len(widgets) == 1
    slideshow = widgets[0]
    assert slideshow["type"] == "slideshow"
    assert slideshow["duration"] == 30
    assert slideshow["segment"] == seg.name
    assert [c["type"] for c in slideshow["content"]] == ["custom", "custom"]
    assert [c["source"] for c in slideshow["content"]] == [
        "widgets/color_radar.py", "widgets/weather.py"
    ]
    assert [c["class"] for c in slideshow["content"]] == [
        "ColorRadar", "Weather"
    ]
    assert all(c["segment"] == seg.name for c in slideshow["content"])
    assert slideshow["content"][1]["params"]["entity_id"] == "weather.home"
    assert slideshow["content"][1]["params"]["days"] == 5


# ---------------------------------------------------------------------------
# color_radar.py
# ---------------------------------------------------------------------------


def test_radar_builds_has_no_entities_and_animates():
    with project_cwd():
        widget = built(radar_cfg())
    assert widget.fetch_plan_items() == []
    assert widget.fetch_entities() == []
    assert widget.wants_animation() is True
    frame0 = widget.render(0.0)
    assert len(frame0) == 64 * 64 * 3
    assert any(frame0)  # non-black
    # Corners are outside the inscribed disc and stay black.
    for x, y in ((0, 0), (63, 0), (0, 63), (63, 63)):
        offset = (y * 64 + x) * 3
        assert frame0[offset:offset + 3] == b"\x00\x00\x00"
    # Centre has colour.
    centre = (32 * 64 + 32) * 3
    assert any(frame0[centre:centre + 3])
    # Many distinct colours and smooth change over time.
    pixels = {frame0[i:i + 3] for i in range(0, len(frame0), 3)}
    assert len(pixels) > 100
    frame_small = widget.render(0.05)
    assert frame_small != frame0
    assert widget.render(0.1) != frame_small


def test_radar_speed_param_defaults_and_invalid_fallback():
    with project_cwd():
        default = built(radar_cfg())
        fast = built(radar_cfg(params={"speed": 2.0}))
        bad = built(radar_cfg(params={"speed": "fast"}))
        zero = built(radar_cfg(params={"speed": 0}))
        negative = built(radar_cfg(params={"speed": -1}))
    assert default._instance.speed == 1.0
    assert fast._instance.speed == 2.0
    assert bad._instance.speed == 1.0
    assert zero._instance.speed == 1.0
    assert negative._instance.speed == 1.0


# ---------------------------------------------------------------------------
# weather.py
# ---------------------------------------------------------------------------


def test_weather_declares_forecast_spec_and_layout_params():
    with project_cwd():
        widget = built(weather_cfg())
        days3 = built(weather_cfg(params={"days": 3}))
        bad_days = built(weather_cfg(params={"days": "lots"}))
    assert widget.fetch_plan_items() == [
        ("forecast", "weather.home", "daily")
    ]
    assert widget.fetch_entities() == []
    assert widget._instance.entities() == [{
        "entity_id": "weather.home",
        "source": "weather_forecast",
        "forecast_type": "daily",
    }]
    assert widget._instance.days == 5
    assert days3._instance.days == 3
    assert bad_days._instance.days == 5
    assert not hasattr(widget._instance, "wants_animation")


def test_weather_requires_entity_id_param():
    with project_cwd():
        bad_cfgs = [
            {"type": "custom", "segment": "main",
             "source": "widgets/weather.py", "class": "Weather"},
            weather_cfg(params={"entity_id": "   "}),
            weather_cfg(params={"entity_id": 12}),
        ]
        for cfg in bad_cfgs:
            try:
                built(cfg)
            except CustomWidgetBuildError as exc:
                msgs = [p.format() for p in exc.problems]
            else:
                raise AssertionError(f"expected build error for {cfg!r}")
            assert any("params.entity_id" in m for m in msgs), msgs


def test_weather_renders_forecast_end_to_end_and_uses_days():
    with project_cwd():
        cfg = weather_cfg(params={"days": 5})
        widget = built(cfg)
        days = sample_days(5)
        client = FakeClient(
            forecasts={("weather.home", "daily"): forecast_result(days)}
        )
        plan = build_fetch_plan([widget], [cfg], client)
        assert [k for k, _ in plan.requests] == [
            "forecast:weather.home:daily"
        ]
        store = InMemoryStore()
        Fetcher(plan, store, 10.0).run_batch()
        assert client.calls == [("forecast", "weather.home", "daily")]
        assert sync_widgets(store, plan.targets) is True
        frame = widget.render(0.0)
    assert len(frame) == 64 * 64 * 3
    assert any(frame)
    # Text colour pixels for temperature and precipitation are present.
    pixels = {frame[i:i + 3] for i in range(0, len(frame), 3)}
    assert bytes((235, 235, 235)) in pixels
    assert bytes((95, 175, 255)) in pixels
    # Sunny icon contributes yellow pixels in the first row.
    assert bytes((255, 210, 0)) in pixels


def test_weather_fewer_days_leave_unused_rows_black():
    with project_cwd():
        widget = built(weather_cfg(params={"days": 5}))
    widget.update(
        forecast_result(sample_days(2)),
        key="forecast:weather.home:daily",
    )
    frame = widget.render(0.0)
    row_h = 64 // 5  # 12
    # First two rows contain pixels; the remaining slots stay black.
    first = frame[0:row_h * 64 * 3]
    assert any(first)
    rest = frame[2 * row_h * 64 * 3:]
    assert rest == bytes(len(rest))


def test_weather_invalid_and_unusable_draw_fallback_symbols():
    with project_cwd():
        widget = built(weather_cfg())
    widget.update(
        ForecastResult("unusable", detail="empty"),
        key="forecast:weather.home:daily",
    )
    unusable = widget.render(0.0)
    assert unusable != bytes(64 * 64 * 3)
    widget.update(
        ForecastResult("ok", days=(
            ForecastDay("2026-12-20", "definitely-unknown", None, None, None),
        )),
        key="forecast:weather.home:daily",
    )
    unknown_day = widget.render(0.0)
    assert unknown_day != bytes(64 * 64 * 3)
    assert any(unknown_day)


def test_weather_wrong_days_and_forecast_error_handling_through_core():
    with project_cwd():
        # hours param falls back to 5; error fetch handled by core grace/❌.
        widget = built(weather_cfg(params={"days": 0}), stale_after=120.0)
        assert widget._instance.days == 5
        with captured_logs("led_matrix_ha_display.widgets.custom") as recs:
            widget.update(
                ForecastResult("error", detail="boom"),
                key="forecast:weather.home:daily",
            )
            frame = widget.render(0.0)
        assert any(frame)
        warnings = [r for r in recs if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "fetch error for forecast:weather.home:daily: boom" in (
            warnings[0].getMessage()
        )
