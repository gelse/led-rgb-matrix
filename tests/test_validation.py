"""Tests for strict config validation and its explained error messages."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display import validation as validation_mod  # noqa: E402
from led_matrix_ha_display.validation import validate  # noqa: E402
from led_matrix_ha_display.widgets.alert import parse_condition  # noqa: E402

GOOD_GLOBAL = {"ha_url": "http://homeassistant.local:8123", "ha_token": "tok",
               "update_interval": 30,
               "led_matrix_driver_root": "/opt/rpi-rgb-led-matrix"}


def run(display, global_cfg=None):
    return validate(global_cfg or dict(GOOD_GLOBAL), display)


def problems_of(result):
    return result[3]


def messages(result):
    return [p.format() for p in result[3]]


def good_display():
    return {
        "segments": [
            {"name": "battery", "top_left": [0, 0], "bottom_right": [63, 63]},
        ],
        "widgets": [
            {"type": "simplebar", "segment": "battery",
             "entity": "sensor.battery_capacity", "min": 0, "max": 100},
        ],
    }


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------


def test_valid_config_has_no_problems():
    settings, segments, widgets, problems = run(good_display())
    assert problems == []
    assert settings.update_interval == 30.0
    assert segments[0].name == "battery"
    assert len(widgets) == 1


def test_empty_lists_are_valid():
    settings, segments, widgets, problems = run(
        {"segments": [], "widgets": []}
    )
    assert problems == []
    assert segments == [] and widgets == []


def test_missing_led_matrix_driver_root():
    cfg = dict(GOOD_GLOBAL)
    del cfg["led_matrix_driver_root"]
    msgs = messages(run(good_display(), cfg))
    assert any('missing required key "led_matrix_driver_root"' in m for m in msgs)
    assert any("config/global.json" in m for m in msgs)


def test_empty_led_matrix_driver_root_rejected():
    cfg = dict(GOOD_GLOBAL)
    cfg["led_matrix_driver_root"] = ""
    msgs = messages(run(good_display(), cfg))
    assert any("led_matrix_driver_root" in m and "non-empty" in m for m in msgs)


def test_non_string_led_matrix_driver_root_rejected():
    cfg = dict(GOOD_GLOBAL)
    cfg["led_matrix_driver_root"] = 123
    msgs = messages(run(good_display(), cfg))
    assert any("led_matrix_driver_root" in m and "non-empty string" in m for m in msgs)


def test_led_matrix_driver_root_present_in_settings():
    settings, _, _, problems = run(good_display())
    assert problems == []
    assert settings.led_matrix_driver_root == "/opt/rpi-rgb-led-matrix"


def test_two_segments_and_widgets_are_valid():
    display = {
        "segments": [
            {"name": "left", "top_left": [0, 0], "bottom_right": [31, 63]},
            {"name": "right", "top_left": [32, 0], "bottom_right": [63, 63]},
        ],
        "widgets": [
            {"type": "simplebar", "segment": "left",
             "entity": "sensor.a", "min": 0, "max": 100},
            {"type": "simplebar", "segment": "right",
             "entity": "sensor.b", "min": 0, "max": 50},
        ],
    }
    _, segments, widgets, problems = run(display)
    assert problems == []
    assert len(segments) == 2 and len(widgets) == 2


def test_segment_without_widget_is_valid():
    display = {
        "segments": [
            {"name": "left", "top_left": [0, 0], "bottom_right": [31, 63]},
            {"name": "right", "top_left": [32, 0], "bottom_right": [63, 63]},
        ],
        "widgets": [
            {"type": "simplebar", "segment": "left",
             "entity": "sensor.a", "min": 0, "max": 100},
        ],
    }
    _, segments, widgets, problems = run(display)
    assert problems == []
    assert len(segments) == 2 and len(widgets) == 1


# ---------------------------------------------------------------------------
# Segments: duplicates, overlap, bounds
# ---------------------------------------------------------------------------


def test_duplicate_segment_names():
    display = good_display()
    display["segments"].append(
        {"name": "battery", "top_left": [0, 0], "bottom_right": [10, 10]}
    )
    msgs = messages(run(display))
    assert any("duplicate segment name" in m for m in msgs)
    assert any('segments[0] already uses "battery"' in m for m in msgs)


def test_overlap_reports_both_entries_and_pixels():
    display = {
        "segments": [
            {"name": "a", "top_left": [0, 0], "bottom_right": [32, 63]},
            {"name": "b", "top_left": [32, 0], "bottom_right": [63, 63]},
        ],
        "widgets": [],
    }
    msgs = messages(run(display))
    overlap = [m for m in msgs if "overlap" in m]
    assert len(overlap) == 1
    assert 'segments[0] "a" and segments[1] "b"' in overlap[0]
    assert "x 32, y 0-63" in overlap[0]
    assert "not even a border" in overlap[0]


def test_touching_border_is_overlap_too():
    display = {
        "segments": [
            {"name": "a", "top_left": [0, 0], "bottom_right": [31, 63]},
            {"name": "b", "top_left": [31, 0], "bottom_right": [63, 63]},
        ],
        "widgets": [],
    }
    assert any("overlap" in m for m in messages(run(display)))


def test_off_panel_coordinate_is_explained():
    display = good_display()
    display["segments"][0]["bottom_right"] = [70, 63]
    msgs = messages(run(display))
    hit = [m for m in msgs if "70" in m]
    assert hit
    assert "outside the panel" in hit[0]
    assert "0 and 63" in hit[0]          # fix hint
    assert hit[0].startswith("config/display.json → segments[0] \"battery\"")


def test_inverted_rectangle():
    display = good_display()
    display["segments"][0]["top_left"] = [10, 10]
    display["segments"][0]["bottom_right"] = [5, 20]
    msgs = messages(run(display))
    assert any("inverted" in m and "swap" in m for m in msgs)


def test_coordinate_wrong_shape():
    display = good_display()
    display["segments"][0]["top_left"] = [0, 0, 0]
    msgs = messages(run(display))
    assert any("[x, y]" in m for m in msgs)


def test_coordinate_non_integer():
    display = good_display()
    display["segments"][0]["top_left"] = ["0", 0]
    msgs = messages(run(display))
    assert any("must be an integer" in m for m in msgs)


def test_missing_segment_key():
    display = good_display()
    del display["segments"]
    msgs = messages(run(display))
    assert any('missing required key "segments"' in m for m in msgs)


def test_unknown_segment_key_suggests_fix():
    display = good_display()
    display["segments"][0]["topLeft"] = [0, 0]
    msgs = messages(run(display))
    assert any('unknown key "topLeft"' in m and 'did you mean "top_left"' in m
               for m in msgs)


def test_missing_segment_field():
    display = good_display()
    del display["segments"][0]["bottom_right"]
    msgs = messages(run(display))
    assert any('missing required key "bottom_right"' in m for m in msgs)


def test_unknown_top_level_display_key():
    display = good_display()
    display["colour"] = "red"
    msgs = messages(run(display))
    assert any('unknown key "colour"' in m for m in msgs)


# ---------------------------------------------------------------------------
# Widgets: type, reference, cardinality, keys, values
# ---------------------------------------------------------------------------


def test_unknown_widget_type_lists_known():
    display = good_display()
    display["widgets"][0]["type"] = "gauge"
    msgs = messages(run(display))
    hit = [m for m in msgs if "unknown widget type" in m]
    assert hit
    assert "simplebar" in hit[0]


def test_missing_widget_type():
    display = good_display()
    del display["widgets"][0]["type"]
    msgs = messages(run(display))
    assert any('missing required key "type"' in m for m in msgs)


def test_dangling_segment_reference():
    display = good_display()
    display["widgets"][0]["segment"] = "nope"
    msgs = messages(run(display))
    hit = [m for m in msgs if "does not exist" in m]
    assert hit
    assert "battery" in hit[0]  # lists the available segments


def test_missing_segment_key_in_widget():
    display = good_display()
    del display["widgets"][0]["segment"]
    msgs = messages(run(display))
    assert any('missing required key "segment"' in m for m in msgs)


def test_two_widgets_on_one_segment():
    display = good_display()
    display["widgets"].append(dict(display["widgets"][0]))
    msgs = messages(run(display))
    hit = [m for m in msgs if "already has a widget" in m]
    assert hit
    assert "widgets[0]" in hit[0]
    assert "at most one widget" in hit[0]


def test_missing_mandatory_widget_keys():
    display = good_display()
    del display["widgets"][0]["entity"]
    del display["widgets"][0]["min"]
    msgs = messages(run(display))
    assert any('missing required key "entity"' in m for m in msgs)
    assert any('missing required key "min"' in m for m in msgs)


def test_min_greater_than_max():
    display = good_display()
    display["widgets"][0]["min"] = 100
    display["widgets"][0]["max"] = 0
    msgs = messages(run(display))
    hit = [m for m in msgs if "must be less than" in m]
    assert hit
    assert "100" in hit[0] and "0" in hit[0]


def test_min_equal_max_rejected():
    display = good_display()
    display["widgets"][0]["min"] = 50
    display["widgets"][0]["max"] = 50
    assert any("must be less than" in m for m in messages(run(display)))


def test_bad_entity_id():
    display = good_display()
    display["widgets"][0]["entity"] = "SolarBattery"
    msgs = messages(run(display))
    hit = [m for m in msgs if "entity" in m and "entity id" in m]
    assert hit
    assert "sensor.battery_capacity" in hit[0]


def test_unknown_widget_key_suggests_fix():
    display = good_display()
    display["widgets"][0]["brightness_level"] = 100
    msgs = messages(run(display))
    assert any('unknown key "brightness_level"' in m
               and 'did you mean "brightness"' in m for m in msgs)


def test_brightness_out_of_range():
    display = good_display()
    display["widgets"][0]["brightness"] = 300
    msgs = messages(run(display))
    assert any("brightness" in m and "0-255" in m for m in msgs)


def test_colour_out_of_range():
    display = good_display()
    display["widgets"][0]["colour"] = [0, 300, 0]
    msgs = messages(run(display))
    assert any("colour[1]" in m and "300" in m for m in msgs)


def test_colour_wrong_shape():
    display = good_display()
    display["widgets"][0]["colour"] = [0, 255]
    msgs = messages(run(display))
    assert any("[r, g, b]" in m for m in msgs)


def test_outline_must_be_bool():
    display = good_display()
    display["widgets"][0]["outline"] = "yes"
    msgs = messages(run(display))
    assert any("outline" in m and "true or false" in m for m in msgs)


def test_show_value_must_be_bool():
    display = good_display()
    display["widgets"][0]["show_value"] = 1
    msgs = messages(run(display))
    assert any("show_value" in m and "true or false" in m for m in msgs)


def test_simplebar_orientation_valid_values():
    for orientation in ("horizontal", "vertical"):
        display = good_display()
        display["widgets"][0]["orientation"] = orientation
        assert problems_of(run(display)) == []


def test_simplebar_orientation_invalid_rejected():
    display = good_display()
    display["widgets"][0]["orientation"] = "sideways"
    msgs = messages(run(display))
    assert any("orientation" in m and "horizontal" in m and "vertical" in m
               for m in msgs)


def test_simplebar_background_valid():
    display = good_display()
    display["widgets"][0]["background"] = {
        "colour": [40, 40, 40], "brightness": 100}
    assert problems_of(run(display)) == []


def test_simplebar_background_default_black_is_valid():
    # background absent -> black/invisible, always valid
    assert problems_of(run(good_display())) == []


def test_simplebar_background_non_dict_rejected():
    display = good_display()
    display["widgets"][0]["background"] = [40, 40, 40]
    msgs = messages(run(display))
    assert any("background" in m and "object" in m for m in msgs)


def test_simplebar_background_unknown_key_rejected():
    display = good_display()
    display["widgets"][0]["background"] = {"colour": [40, 40, 40], "hue": 1}
    msgs = messages(run(display))
    assert any("background" in m and "unknown key" in m for m in msgs)


def test_simplebar_background_colour_checked():
    display = good_display()
    display["widgets"][0]["background"] = {"colour": [300, 0, 0]}
    msgs = messages(run(display))
    assert any("background.colour" in m for m in msgs)


def test_simplebar_background_brightness_checked():
    display = good_display()
    display["widgets"][0]["background"] = {"brightness": 999}
    msgs = messages(run(display))
    assert any("background.brightness" in m for m in msgs)


def test_brightness_gradient_elements_checked():
    display = good_display()
    display["widgets"][0]["brightness_gradient"] = [100, 999]
    msgs = messages(run(display))
    assert any("brightness_gradient[1]" in m for m in msgs)


def test_colour_gradient_elements_checked():
    display = good_display()
    display["widgets"][0]["colour_gradient"] = [[255, 0, 0], "red"]
    msgs = messages(run(display))
    assert any("colour_gradient[1]" in m for m in msgs)


def test_non_numeric_min():
    display = good_display()
    display["widgets"][0]["min"] = "zero"
    msgs = messages(run(display))
    assert any("min" in m and "must be a number" in m for m in msgs)


# ---------------------------------------------------------------------------
# global.json
# ---------------------------------------------------------------------------


def test_missing_ha_url():
    cfg = dict(GOOD_GLOBAL)
    del cfg["ha_url"]
    msgs = messages(run(good_display(), cfg))
    assert any("config/global.json → ha_url" in m
               and "missing required key" in m for m in msgs)


def test_bad_ha_url_scheme():
    cfg = dict(GOOD_GLOBAL)
    cfg["ha_url"] = "homeassistant.local"
    msgs = messages(run(good_display(), cfg))
    assert any("not an http(s) URL" in m for m in msgs)


def test_update_interval_must_be_positive():
    cfg = dict(GOOD_GLOBAL)
    cfg["update_interval"] = 0
    msgs = messages(run(good_display(), cfg))
    assert any("update_interval" in m and "greater than 0" in m for m in msgs)


def test_empty_token_rejected():
    cfg = dict(GOOD_GLOBAL)
    cfg["ha_token"] = ""
    msgs = messages(run(good_display(), cfg))
    assert any("ha_token" in m and "non-empty" in m for m in msgs)


def test_ha_token_value_not_echoed_in_error():
    sentinel = "SENTINEL_HA_TOKEN_DO_NOT_LOG"
    cfg = dict(GOOD_GLOBAL)
    cfg["ha_token"] = [sentinel]
    msgs = messages(run(good_display(), cfg))
    assert any("ha_token" in m and "string" in m and "list" in m
               for m in msgs)
    assert all(sentinel not in m for m in msgs)


def test_unknown_global_key_suggests_fix():
    cfg = dict(GOOD_GLOBAL)
    cfg["ha_urll"] = "http://x"
    msgs = messages(run(good_display(), cfg))
    assert any('unknown key "ha_urll"' in m and 'did you mean "ha_url"' in m
               for m in msgs)


# ---------------------------------------------------------------------------
# Segment outline
# ---------------------------------------------------------------------------


def outline_display(outline):
    display = good_display()
    display["segments"][0]["outline"] = outline
    return display


def test_outline_number_shorthand_sets_white_full_brightness():
    settings, segments, widgets, problems = run(outline_display(2))
    assert problems == []
    seg = segments[0]
    assert seg.has_outline
    assert seg.outline_size == 2
    assert seg.outline_colour == (255, 255, 255)
    assert seg.outline_brightness == 255


def test_outline_zero_means_no_outline():
    settings, segments, widgets, problems = run(outline_display(0))
    assert problems == []
    assert not segments[0].has_outline


def test_outline_object_with_all_three_keys():
    display = outline_display({"size": 1, "colour": [255, 0, 0],
                               "brightness": 128})
    settings, segments, widgets, problems = run(display)
    assert problems == []
    seg = segments[0]
    assert seg.outline_size == 1
    assert seg.outline_colour == (255, 0, 0)
    assert seg.outline_brightness == 128


def test_outline_out_of_range_explains_bounds():
    msgs = messages(run(outline_display(4)))
    assert any("outline: 4 is out of range" in m
               and "between 0 and 3" in m for m in msgs)
    assert any('e.g. "outline": 2' in m for m in msgs)


def test_outline_rejects_bool():
    msgs = messages(run(outline_display(True)))
    assert any("outline: True must be an integer 0-3 or an object" in m
               for m in msgs)


def test_outline_rejects_string():
    msgs = messages(run(outline_display("2")))
    assert any("outline: '2' must be an integer 0-3 or an object" in m
               for m in msgs)


def test_outline_object_missing_size():
    msgs = messages(run(outline_display({"colour": [0, 255, 0],
                                         "brightness": 100})))
    assert any('outline: missing required key "size"' in m for m in msgs)
    assert any("requires size, colour and brightness" in m for m in msgs)


def test_outline_object_missing_all_three_lists_each():
    msgs = messages(run(outline_display({})))
    assert sum('outline: missing required key' in m for m in msgs) == 3


def test_outline_object_unknown_key_suggests_colour():
    display = outline_display({"size": 1, "color": [255, 255, 255],
                               "brightness": 10})
    msgs = messages(run(display))
    assert any('outline: unknown key "color"' in m
               and 'did you mean "colour"' in m for m in msgs)


def test_outline_object_size_range():
    display = outline_display({"size": 9, "colour": [1, 2, 3],
                               "brightness": 10})
    msgs = messages(run(display))
    assert any("outline: size 9 must be an integer between 0 and 3" in m
               for m in msgs)


def test_outline_object_colour_is_checked():
    display = outline_display({"size": 1, "colour": [0, 300, 0],
                               "brightness": 10})
    msgs = messages(run(display))
    assert any("outline.colour[1]: 300 must be an integer between 0 and 255"
               in m for m in msgs)


def test_outline_object_brightness_is_checked():
    display = outline_display({"size": 1, "colour": [1, 2, 3],
                               "brightness": 300})
    msgs = messages(run(display))
    assert any("outline.brightness: 300" in m and "0-255" in m
               for m in msgs)


def test_outline_too_thick_for_segment_explains_max():
    display = {
        "segments": [{"name": "tiny", "top_left": [0, 0],
                      "bottom_right": [3, 3], "outline": 3}],
        "widgets": [],
    }
    msgs = messages(run(display))
    assert any("size 3 leaves no room for content in a 4×4 segment" in m
               for m in msgs)
    assert any("reduce size to at most 1" in m for m in msgs)


def test_outline_fits_when_segment_is_large_enough():
    display = {
        "segments": [{"name": "box", "top_left": [0, 0],
                      "bottom_right": [7, 7], "outline": 3}],
        "widgets": [],
    }
    settings, segments, widgets, problems = run(display)
    assert problems == []
    assert segments[0].outline_size == 3


# ---------------------------------------------------------------------------
# Aggregation and message shape
# ---------------------------------------------------------------------------


def test_all_problems_reported_in_one_run():
    display = {
        "segments": [
            {"name": "a", "top_left": [0, 0], "bottom_right": [70, 63]},
            {"name": "a", "top_left": [10, 0], "bottom_right": [20, 63]},
        ],
        "widgets": [
            {"type": "gauge", "segment": "missing"},
            {"type": "simplebar", "segment": "a"},
        ],
    }
    problems = problems_of(run(display))
    # off-panel + duplicate + unknown type + dangling ref + missing keys
    assert len(problems) >= 5


def test_every_message_has_file_entry_and_fix():
    display = good_display()
    display["segments"][0]["bottom_right"] = [70, 63]
    display["widgets"][0]["min"] = 100
    display["widgets"][0]["max"] = 0
    for problem in problems_of(run(display)):
        text = problem.format()
        assert text.startswith("config/")
        assert " → " in text
        assert ": " in text
        assert " — " in text  # every content problem carries a fix hint


def test_widget_errors_addressed_by_index():
    display = good_display()
    display["widgets"][0]["min"] = 100
    display["widgets"][0]["max"] = 0
    msgs = messages(run(display))
    assert any(m.startswith("config/display.json → widgets[0]:") for m in msgs)


# ---------------------------------------------------------------------------
# alert widget validation
# ---------------------------------------------------------------------------


def test_valid_alert_passes():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.battery_capacity",
                "condition": "0 <= x && x <= 45",
                "symbol": "battery_low.ppm",
                "text": "Battery low!",
            }],
        }],
    }
    assert problems_of(run(display)) == []


def test_alert_display_duration_must_be_int_ge_1():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 0,
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("display_duration" in m for m in msgs)


def test_alert_display_duration_must_be_integer():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": "2",
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("display_duration" in m for m in msgs)


def test_alert_alerts_must_be_array():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": "not-an-array",
        }],
    }
    msgs = messages(run(display))
    assert any("alerts" in m and "array" in m for m in msgs)


def test_alert_alerts_needs_at_least_one():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [],
        }],
    }
    msgs = messages(run(display))
    assert any("alerts" in m and "at least one" in m for m in msgs)


def test_alert_unknown_key_rejected():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "colour": [0, 255, 0],
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("colour" in m and "unknown key" in m for m in msgs)


def test_alert_alert_entry_unknown_key_rejected():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
                "bogus": 1,
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("alerts[0]" in m and "unknown key" in m for m in msgs)


def test_alert_bad_entity_id():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "not-an-entity", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("entity" in m and "entity id" in m for m in msgs)


def test_alert_bad_condition_syntax():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.x", "condition": "x = 1",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("condition" in m for m in msgs)


def test_alert_bad_variable():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.x", "condition": "y > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("condition" in m and "variable" in m for m in msgs)


def test_alert_missing_symbol_file():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "does-not-exist.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("symbol" in m and "not found" in m for m in msgs)


def test_alert_valid_symbol_passes():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    assert problems_of(run(display)) == []


def _alert_display(alert_overrides=None):
    alert = {
        "entity": "sensor.x", "condition": "x > 0",
        "symbol": "battery_low", "text": "X",
    }
    alert.update(alert_overrides or {})
    return {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2, "alerts": [alert],
        }],
    }


def test_alert_valid_symbol_stem_passes():
    assert problems_of(run(_alert_display())) == []


def test_alert_condition_parity_between_validation_and_runtime():
    """Validation and runtime evaluation accept/reject identical expressions."""
    accepted = [
        "0 <= x <= 45",
        "0 <= x && x <= 45",
        "x > 0 || x < -10",
        "not (x == 1)",
        "-x < 0",
        "x + 1 > 2 * x",
        "x % 2 == 0",
        "x // 2 == 1",
        "x ** 2 > 1",
        "x != 0 and x < 100",
        "x == 3.5",
        "1 < x < 10",
    ]
    rejected = [
        "x = 1",                # syntax error
        "y > 0",                # forbidden variable name
        "x.real > 0",           # Attribute node
        "__import__('os')",     # Call node
        "x[0] > 1",             # Subscript node
        "[1, 2] == x",          # List node
        "{'a': 1} == x",        # Dict node
        "(1, 2) == x",          # Tuple node
        "(x := 1)",             # NamedExpr node
        "x if x else 0",        # IfExp node
        "lambda: 1",            # Lambda node
        "f'{x}' == 'a'",        # JoinedStr node
    ]
    for condition in accepted:
        assert parse_condition(condition)(1) in (True, False), condition
        msgs = messages(run(_alert_display({"condition": condition})))
        assert msgs == [], (condition, msgs)
    for condition in rejected:
        try:
            parse_condition(condition)
        except ValueError:
            pass
        else:
            assert False, f"runtime parser accepted {condition!r}"
        msgs = messages(run(_alert_display({"condition": condition})))
        assert any("condition:" in m for m in msgs), (condition, msgs)


def test_alert_condition_error_messages_unchanged():
    try:
        parse_condition("y > 0")
    except ValueError as exc:
        assert str(exc) == "unsupported variable 'y': only `x` is allowed"
    else:
        assert False, "expected ValueError for forbidden variable"
    try:
        parse_condition("x.real > 0")
    except ValueError as exc:
        assert str(exc) == "unsupported expression node: Attribute"
    else:
        assert False, "expected ValueError for forbidden node"
    node_msgs = messages(run(_alert_display({"condition": "x.real > 0"})))
    assert any("unsupported node: Attribute" in m for m in node_msgs)
    var_msgs = messages(run(_alert_display({"condition": "y > 0"})))
    assert any("unsupported variable 'y': only `x` allowed" in m
               for m in var_msgs)


def test_alert_symbol_directory_without_resolutions_reported():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "empty-symbol").mkdir()
        old = validation_mod.SYMBOLS_DIR
        validation_mod.SYMBOLS_DIR = root
        try:
            msgs = messages(run(_alert_display(
                {"symbol": "empty-symbol"})))
        finally:
            validation_mod.SYMBOLS_DIR = old
    assert any("symbol" in m and "no resolution files" in m for m in msgs)


def test_alert_rejects_unsafe_symbol_names():
    for symbol in ("../battery_low", "../battery_low.ppm", "/etc/passwd",
                   "battery_low/../alert", "battery_low/alert", "..", ".",
                   "..\\battery_low", "battery_low\n"):
        msgs = messages(run(_alert_display({"symbol": symbol})))
        assert any("symbol" in m and "not a valid symbol name" in m
                   for m in msgs), symbol


def test_alert_rejects_symbol_symlink_escape():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "symbols"
        outside = Path(tmp) / "outside"
        root.mkdir()
        outside.mkdir()
        (outside / "16x16.ppm").write_bytes(
            b"P6\n16 16\n255\n" + bytes((255, 0, 0)) * 16 * 16
        )
        (root / "escape").symlink_to(outside, target_is_directory=True)
        old = validation_mod.SYMBOLS_DIR
        validation_mod.SYMBOLS_DIR = root
        try:
            msgs = messages(run(_alert_display({"symbol": "escape"})))
        finally:
            validation_mod.SYMBOLS_DIR = old
    assert any("symbol" in m and "not a valid symbol name" in m
               for m in msgs)


def test_alert_show_text_false_passes():
    assert problems_of(run(_alert_display({"show_text": False}))) == []


def test_alert_show_text_must_be_bool():
    msgs = messages(run(_alert_display({"show_text": "no"})))
    assert any("show_text" in m for m in msgs)


def test_alert_multiple_alerts_valid():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [
                {"entity": "sensor.a", "condition": "x > 0",
                 "symbol": "battery_low.ppm", "text": "A"},
                {"entity": "sensor.b", "condition": "x < 100",
                 "symbol": "alert2.ppm", "text": "B"},
            ],
        }],
    }
    assert problems_of(run(display)) == []


def test_alert_missing_segment_reference():
    display = {
        "segments": [{"name": "other", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("segment" in m and "does not exist" in m for m in msgs)


# ---------------------------------------------------------------------------
# alert widget: no_alert_widget validation
# ---------------------------------------------------------------------------


def test_alert_no_alert_widget_valid():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "no_alert_widget": {
                "type": "simplebar",
                "segment": "bottom",
                "entity": "sensor.x",
                "min": 0,
                "max": 100,
            },
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    assert problems_of(run(display)) == []


def test_alert_no_alert_widget_invalid_type():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "no_alert_widget": {
                "type": "nonexistent",
                "segment": "bottom",
                "entity": "sensor.x",
                "min": 0,
                "max": 100,
            },
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("no_alert_widget" in m and "type" in m for m in msgs)


def test_alert_no_alert_widget_container_allowed():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "no_alert_widget": {
                "type": "slideshow",
                "segment": "bottom",
                "duration": 5,
                "content": [{"type": "simplebar", "segment": "bottom",
                             "entity": "sensor.x", "min": 0, "max": 100}],
            },
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    assert problems_of(run(display)) == []


def test_alert_no_alert_widget_segment_mismatch():
    display = {
        "segments": [
            {"name": "bottom", "top_left": [0, 0], "bottom_right": [63, 63]},
            {"name": "other", "top_left": [0, 0], "bottom_right": [63, 63]},
        ],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "no_alert_widget": {
                "type": "simplebar",
                "segment": "other",
                "entity": "sensor.x",
                "min": 0,
                "max": 100,
            },
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("no_alert_widget" in m and "segment" in m and "match" in m
               for m in msgs)


def test_alert_no_alert_widget_not_dict():
    display = {
        "segments": [{"name": "bottom", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "bottom",
            "display_duration": 2,
            "no_alert_widget": "not-a-dict",
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "battery_low.ppm", "text": "X",
            }],
        }],
    }
    msgs = messages(run(display))
    assert any("no_alert_widget" in m and "object" in m for m in msgs)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")


# ---------------------------------------------------------------------------
# Slideshow (container) validation
# ---------------------------------------------------------------------------


def slideshow_display(**overrides):
    widget = {"type": "slideshow", "segment": "battery",
              "content": [{"type": "simplebar", "segment": "battery",
                           "entity": "sensor.battery_capacity",
                           "min": 0, "max": 100}]}
    widget.update(overrides)
    display = good_display()
    display["widgets"] = [widget]
    return display


def test_valid_slideshow_passes():
    settings, segments, widgets, problems = run(slideshow_display())
    assert problems == []


def test_slideshow_duration_integer_ok():
    assert problems_of(run(slideshow_display(duration=1))) == []
    assert problems_of(run(slideshow_display(duration=300))) == []


def test_slideshow_duration_must_be_whole_seconds():
    for bad in (0, -5, 2.5, "10", True, None):
        msgs = messages(run(slideshow_display(duration=bad)))
        needle = (f"duration: {bad!r} must be a whole number of seconds, "
                  "at least 1")
        hits = [m for m in msgs if needle in m]
        assert hits, (bad, msgs)
        assert 'e.g. "duration": 10' in hits[0]


def test_slideshow_content_required():
    display = good_display()
    display["widgets"] = [{"type": "slideshow", "segment": "battery"}]
    msgs = messages(run(display))
    assert any('missing required key "content"' in m for m in msgs), msgs


def test_slideshow_content_must_be_array():
    msgs = messages(run(slideshow_display(content={"type": "simplebar"})))
    assert any("content: {'type': 'simplebar'} must be an array" in m
               for m in msgs), msgs


def test_slideshow_content_needs_at_least_one_widget():
    msgs = messages(run(slideshow_display(content=[])))
    assert any("content: must contain at least one widget — add one" in m
               for m in msgs), msgs


def test_content_entry_must_be_object():
    msgs = messages(run(slideshow_display(content=["x"])))
    assert any("widgets[0] content[0]: 'x' must be an object" in m
               for m in msgs), msgs


def test_content_segment_must_match_slideshow():
    bad = {"type": "simplebar", "segment": "bottom",
           "entity": "sensor.x", "min": 0, "max": 100}
    msgs = messages(run(slideshow_display(content=[bad])))
    assert any("widgets[0] content[0]: segment: 'bottom' must match the "
               "slideshow's segment 'battery'" in m for m in msgs), msgs
    assert any("set them to 'battery'" in m for m in msgs), msgs


def test_content_segment_required_with_decorative_hint():
    bad = {"type": "simplebar", "entity": "sensor.x", "min": 0, "max": 100}
    msgs = messages(run(slideshow_display(content=[bad])))
    assert any('widgets[0] content[0]: missing required key "segment"' in m
               for m in msgs), msgs
    assert any("decorative" in m for m in msgs), msgs


def test_content_child_keys_validated():
    bad = {"type": "simplebar", "segment": "battery"}  # entity/min/max gone
    msgs = messages(run(slideshow_display(content=[bad])))
    for key in ("entity", "min", "max"):
        assert any(f'content[0]: missing required key "{key}"' in m
                   for m in msgs), (key, msgs)


def test_content_unknown_key_suggests():
    bad = {"type": "simplebar", "segment": "battery",
           "entity": "sensor.x", "min": 0, "max": 100,
           "coloure": [0, 0, 0]}
    msgs = messages(run(slideshow_display(content=[bad])))
    assert any("widgets[0] content[0]: unknown key \"coloure\" — "
               "did you mean \"colour\"" in m for m in msgs), msgs


def test_nested_slideshow_forbidden():
    nested = {"type": "slideshow", "segment": "battery",
              "content": [{"type": "simplebar", "segment": "battery",
                           "entity": "sensor.x", "min": 0, "max": 100}]}
    msgs = messages(run(slideshow_display(content=[nested])))
    assert any("content[0]: type: 'slideshow' is not allowed inside "
               "content" in m for m in msgs), msgs
    assert any("known types: alert, simplebar, statistics" in m for m in msgs), msgs


def test_bad_child_type_message():
    bad = {"type": "nope", "segment": "battery"}
    msgs = messages(run(slideshow_display(content=[bad])))
    assert any("content[0]: unknown widget type 'nope'" in m for m in msgs), \
        msgs


def test_slideshow_holds_segment_slot():
    display = slideshow_display()
    display["widgets"].append({"type": "simplebar", "segment": "battery",
                               "entity": "sensor.y", "min": 0, "max": 100})
    msgs = messages(run(display))
    assert any('segment "battery" already has a widget (widgets[0])' in m
               for m in msgs), msgs


def test_errors_aggregate_across_parent_and_children():
    display = slideshow_display(duration=0)
    display["widgets"][0]["content"].append(
        {"type": "simplebar", "segment": "bottom",
         "entity": "sensor.x", "min": 0, "max": 100})
    msgs = messages(run(display))
    assert any("duration: 0 must be a whole number" in m for m in msgs), msgs
    assert any("content[1]" in m and "must match" in m for m in msgs), msgs


# ---------------------------------------------------------------------------
# Statistics widget validation
# ---------------------------------------------------------------------------


def statistics_display(widget_overrides=None, entities=None):
    widget = {"type": "statistics", "segment": "battery"}
    if entities is None:
        entities = [{"entity_id": "sensor.battery_capacity",
                     "name": "Battery", "colour": [0, 255, 0],
                     "min": 0, "max": 100, "display_legend": True}]
    widget["entities"] = entities
    if widget_overrides:
        widget.update(widget_overrides)
    display = good_display()
    display["widgets"] = [widget]
    return display


def test_valid_statistics_passes():
    assert problems_of(run(statistics_display())) == []


def test_statistics_vocabulary_ok():
    for period in ("5min", "15min", "30min", "1hour"):
        for shown in ("6hour", "1day", "1week"):
            msgs = messages(run(statistics_display(
                {"period": period, "period_to_show": shown})))
            assert msgs == [], (period, shown, msgs)


def test_statistics_unknown_top_level_key():
    msgs = messages(run(statistics_display({"duration": 5})))
    hits = [m for m in msgs if 'unknown key "duration"' in m]
    assert hits, msgs


def test_statistics_missing_entities_required():
    display = statistics_display()
    del display["widgets"][0]["entities"]
    msgs = messages(run(display))
    assert any('missing required key "entities"' in m for m in msgs), msgs


def test_statistics_period_typo_suggests_fix():
    msgs = messages(run(statistics_display({"period": "15minn"})))
    hits = [m for m in msgs if "period: '15minn' is not a valid value" in m]
    assert hits, msgs
    assert 'did you mean "15min"?' in hits[0]
    assert "valid values: 5min, 15min, 30min, 1hour" in hits[0]


def test_statistics_period_to_show_typo_suggests_fix():
    msgs = messages(run(statistics_display({"period_to_show": "2days"})))
    hits = [m for m in msgs
            if "period_to_show: '2days' is not a valid value" in m]
    assert hits, msgs
    assert 'did you mean "1day"?' in hits[0]
    assert "valid values: 6hour, 1day, 1week" in hits[0]


def test_statistics_chart_type_only_line():
    msgs = messages(run(statistics_display({"chart_type": "pie"})))
    hits = [m for m in msgs
            if "chart_type: 'pie' is not a known chart type" in m]
    assert hits, msgs
    assert "valid values: line" in hits[0]
    assert problems_of(run(statistics_display({"chart_type": "line"}))) == []


def test_statistics_gridlines_bool():
    msgs = messages(run(statistics_display({"gridlines": "yes"})))
    assert any("gridlines: 'yes' must be true or false" in m
               for m in msgs), msgs


def test_statistics_gridlines_brightness_range():
    msgs = messages(run(statistics_display({"gridlines_brightness": 300})))
    hits = [m for m in msgs
            if "gridlines_brightness: 300 is outside the valid range 0-255"
            in m]
    assert hits, msgs


def test_statistics_entities_must_be_array():
    msgs = messages(run(statistics_display({"entities": "sensor.a"})))
    assert any("entities: 'sensor.a' must be an array" in m for m in msgs), \
        msgs


def test_statistics_entities_needs_at_least_one():
    msgs = messages(run(statistics_display(entities=[])))
    hits = [m for m in msgs
            if "entities: must contain at least one entity" in m]
    assert hits, msgs
    assert "display_legend" in hits[0]  # full example entry in the hint


def test_statistics_entities_at_most_five():
    many = [dict(entity_id=f"sensor.e{i}", name=f"E{i}",
                 colour=[1, 2, 3], min=0, max=1,
                 display_legend=False)
            for i in range(6)]
    msgs = messages(run(statistics_display(entities=many)))
    hits = [m for m in msgs
            if "entities: 6 entries — at most 5" in m]
    assert hits, msgs
    assert "remove 1" in hits[0]


def test_statistics_entity_entry_must_be_object():
    msgs = messages(run(statistics_display(entities=["junk"])))
    hits = [m for m in msgs if "'junk' must be an object" in m]
    assert hits and "widgets[0] entities[0]" in hits[0], msgs


def test_statistics_entity_unknown_key():
    msgs = messages(run(statistics_display(entities=[
        {"entity_id": "sensor.a", "name": "A", "colour": [1, 2, 3],
         "min": 0, "max": 1, "display_legend": False, "minn": 5}])))
    hits = [m for m in msgs if 'unknown key "minn"' in m]
    assert hits, msgs
    assert "widgets[0] entities[0]" in hits[0]
    assert 'did you mean "min"?' in hits[0]


def test_statistics_entity_missing_keys():
    msgs = messages(run(statistics_display(entities=[{}])))
    for key in ("entity_id", "name", "colour", "min", "max",
                "display_legend"):
        assert any(f'missing required key "{key}"' in m
                   and "widgets[0] entities[0]" in m for m in msgs), \
            (key, msgs)


def test_statistics_entity_field_errors():
    entry = {"entity_id": "nope", "name": "  ", "colour": [0, 999],
             "min": 100, "max": 1, "display_legend": "true"}
    msgs = messages(run(statistics_display(entities=[entry])))
    assert any("entity_id: 'nope' is not a valid Home Assistant entity id"
               in m for m in msgs), msgs
    assert any("name: '  ' must be a non-empty string" in m
               for m in msgs), msgs
    assert any("colour must be [r, g, b] with integers 0-255" in m
               for m in msgs), msgs
    assert any("min (100) must be less than max (1)" in m
               for m in msgs), msgs
    assert any("display_legend: 'true' must be true or false" in m
               for m in msgs), msgs


def test_statistics_duplicate_entity_rejected():
    entry = {"entity_id": "sensor.a", "name": "A", "colour": [1, 2, 3],
             "min": 0, "max": 1, "display_legend": False}
    dup = dict(entry, name="A again")
    msgs = messages(run(statistics_display(entities=[entry, dup])))
    hits = [m for m in msgs
            if "entity_id: 'sensor.a' is listed twice (entities[0])" in m]
    assert hits, msgs
    assert "each entity may appear once" in hits[0]


def test_statistics_inside_slideshow_validates_with_paths():
    display = good_display()
    display["widgets"] = [{
        "type": "slideshow", "segment": "battery", "duration": 5,
        "content": [dict(statistics_display()["widgets"][0],
                         segment="battery",
                         period="15minn")],
    }]
    msgs = messages(run(display))
    hits = [m for m in msgs
            if "widgets[0] content[0]: period: '15minn'" in m]
    assert hits, msgs
    assert 'did you mean "15min"?' in hits[0]


def test_statistics_entity_errors_inside_slideshow():
    display = good_display()
    display["widgets"] = [{
        "type": "slideshow", "segment": "battery", "duration": 5,
        "content": [dict(statistics_display()["widgets"][0],
                         segment="battery",
                         entities=[{"entity_id": "bad id"}])],
    }]
    msgs = messages(run(display))
    hits = [m for m in msgs
            if "widgets[0] content[0] entities[0]" in m
            and "entity_id" in m]
    assert hits, msgs
