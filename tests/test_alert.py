"""Tests for the alert widget: condition evaluation, symbol rendering,
offline display, and multi-alert rotation."""

import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.compositor import Compositor  # noqa: E402
from led_matrix_ha_display.ha_client import EntityResult  # noqa: E402
from led_matrix_ha_display.segments import Segment  # noqa: E402
from led_matrix_ha_display.widgets import alert as alert_mod  # noqa: E402
from led_matrix_ha_display.widgets import create_widget  # noqa: E402

FRAME_BYTES = 64 * 64 * 3
SEG = Segment("bottom", 0, 0, 63, 63)


def widget_cfg(**overrides):
    cfg = {
        "type": "alert",
        "segment": "bottom",
        "display_duration": 2,
        "alerts": [
            {
                "entity": "sensor.battery_capacity",
                "condition": "0 <= x && x <= 45",
                "symbol": "battery_low.ppm",
                "text": "Battery low!",
            }
        ],
    }
    cfg.update(overrides)
    return cfg


def make_widget(**overrides):
    return create_widget(widget_cfg(**overrides), SEG)


def ok(value):
    return EntityResult("ok", value=value, unit="%")


def error():
    return EntityResult("error", detail="connection refused")


def unusable():
    return EntityResult("unusable", detail="404")


def sha(frame: bytes) -> str:
    return hashlib.sha256(frame).hexdigest()


def black(frame: bytes) -> bool:
    return all(b == 0 for b in frame)


# ---------------------------------------------------------------------------
# Build / config
# ---------------------------------------------------------------------------


def test_build_widget_creates_alert():
    w = make_widget()
    assert w.segment.name == "bottom"
    assert w.display_duration == 2
    assert len(w.alerts) == 1
    assert w.alerts[0]["entity"] == "sensor.battery_capacity"


def test_fetch_entities_returns_all_alert_entities():
    w = make_widget(alerts=[
        {"entity": "sensor.a", "condition": "x > 0",
         "symbol": "battery_low.ppm", "text": "A"},
        {"entity": "sensor.b", "condition": "x > 10",
         "symbol": "alert2.ppm", "text": "B"},
    ])
    assert w.fetch_entities() == ["sensor.a", "sensor.b"]


def test_bad_condition_rejected_at_build_time():
    try:
        make_widget(alerts=[{
            "entity": "sensor.x",
            "condition": "x = 1",  # assignment, not comparison
            "symbol": "battery_low.ppm",
            "text": "Bad",
        }])
    except ValueError:
        pass
    else:
        assert False, "expected ValueError for bad condition"


def test_bad_variable_rejected_at_build_time():
    try:
        make_widget(alerts=[{
            "entity": "sensor.x",
            "condition": "y > 0",  # y is not allowed, only x
            "symbol": "battery_low.ppm",
            "text": "Bad",
        }])
    except ValueError:
        pass
    else:
        assert False, "expected ValueError for bad variable"


def test_missing_symbol_fails_at_build_time():
    try:
        make_widget(alerts=[{
            "entity": "sensor.x",
            "condition": "x > 0",
            "symbol": "does-not-exist.ppm",
            "text": "Bad",
        }])
    except FileNotFoundError:
        pass
    else:
        assert False, "expected FileNotFoundError for missing symbol"


def test_malformed_symbol_ppm_fails_at_build_time():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "symbols"
        (root / "broken").mkdir(parents=True)
        (root / "broken" / "16x16.ppm").write_bytes(b"not a PPM")
        old = alert_mod.SYMBOLS_DIR
        alert_mod.SYMBOLS_DIR = root
        try:
            try:
                make_widget(alerts=[{
                    "entity": "sensor.x",
                    "condition": "x > 0",
                    "symbol": "broken",
                    "text": "Bad",
                }])
            except RuntimeError as exc:
                assert "malformed PPM" in str(exc), exc
                assert "broken" in str(exc), exc
            else:
                assert False, "expected RuntimeError for malformed symbol"
        finally:
            alert_mod.SYMBOLS_DIR = old


def test_truncated_symbol_ppm_fails_at_build_time():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "symbols"
        (root / "broken").mkdir(parents=True)
        (root / "broken" / "16x16.ppm").write_bytes(
            b"P6\n16 16\n255\n" + b"\x00\x00\x00"
        )
        old = alert_mod.SYMBOLS_DIR
        alert_mod.SYMBOLS_DIR = root
        try:
            try:
                make_widget(alerts=[{
                    "entity": "sensor.x",
                    "condition": "x > 0",
                    "symbol": "broken",
                    "text": "Bad",
                }])
            except RuntimeError as exc:
                assert "malformed PPM" in str(exc), exc
                assert "truncated payload" in str(exc), exc
            else:
                assert False, "expected RuntimeError for truncated symbol"
        finally:
            alert_mod.SYMBOLS_DIR = old


# ---------------------------------------------------------------------------
# Condition evaluation
# ---------------------------------------------------------------------------


def test_condition_true_in_range():
    w = make_widget()
    assert w.alerts[0]["condition"](30) is True


def test_condition_false_outside_range():
    w = make_widget()
    assert w.alerts[0]["condition"](50) is False


def test_condition_false_at_boundary():
    w = make_widget()
    assert w.alerts[0]["condition"](45) is True   # inclusive
    assert w.alerts[0]["condition"](46) is False


def test_condition_negative():
    w = make_widget()
    assert w.alerts[0]["condition"](-1) is False


# ---------------------------------------------------------------------------
# Active-alert detection
# ---------------------------------------------------------------------------


def test_no_active_alerts_when_no_data():
    w = make_widget()
    assert w._active_alerts() == []


def test_active_alert_when_condition_true():
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(30)
    active = w._active_alerts()
    assert len(active) == 1
    assert active[0]["entity"] == "sensor.battery_capacity"


def test_not_active_when_condition_false():
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(80)
    assert w._active_alerts() == []


def test_active_alert_when_entity_error():
    w = make_widget()
    w._results["sensor.battery_capacity"] = error()
    active = w._active_alerts()
    assert len(active) == 1
    assert active[0]["entity"] == "sensor.battery_capacity"


def test_active_alert_when_entity_unusable():
    w = make_widget()
    w._results["sensor.battery_capacity"] = unusable()
    active = w._active_alerts()
    assert len(active) == 1
    assert active[0]["entity"] == "sensor.battery_capacity"


# ---------------------------------------------------------------------------
# Rendering: black when nothing active
# ---------------------------------------------------------------------------


def test_render_black_when_no_alerts_active():
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(80)
    frame = w.render(0.0)
    assert len(frame) == FRAME_BYTES
    assert black(frame)


def test_render_black_when_no_results():
    w = make_widget()
    frame = w.render(0.0)
    assert black(frame)


# ---------------------------------------------------------------------------
# Rendering: symbol + text when alert active
# ---------------------------------------------------------------------------


def test_render_symbol_when_active():
    comp = Compositor()
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(30)
    frame = comp.compose([w], 5.0)
    assert not black(frame)
    # Symbol should appear somewhere in the upper half
    found = False
    for y in range(0, 32):
        for x in range(64):
            i = (y * 64 + x) * 3
            if frame[i:i + 3] != b"\x00\x00\x00":
                found = True
                break
        if found:
            break
    assert found, "no symbol pixels found"


def test_render_text_when_active():
    comp = Compositor()
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(30)
    frame = comp.compose([w], 5.0)
    # White text pixels should appear below the symbol
    found = False
    for y in range(32, 64):
        for x in range(64):
            i = (y * 64 + x) * 3
            if frame[i:i + 3] == bytes((255, 255, 255)):
                found = True
                break
        if found:
            break
    assert found, "no text pixels found"


# ---------------------------------------------------------------------------
# Rendering: offline when entity unreachable
# ---------------------------------------------------------------------------


def test_render_offline_when_entity_error():
    comp = Compositor()
    w = make_widget()
    w._results["sensor.battery_capacity"] = error()
    frame = comp.compose([w], 5.0)
    assert not black(frame)
    # Red cross pixels
    found_red = False
    for y in range(64):
        for x in range(64):
            i = (y * 64 + x) * 3
            if frame[i:i + 3] == bytes((255, 0, 0)):
                found_red = True
                break
        if found_red:
            break
    assert found_red, "no red cross pixels found"


def test_render_offline_when_entity_unusable():
    comp = Compositor()
    w = make_widget()
    w._results["sensor.battery_capacity"] = unusable()
    frame = comp.compose([w], 5.0)
    assert not black(frame)


# ---------------------------------------------------------------------------
# Multi-alert rotation
# ---------------------------------------------------------------------------


def test_multiple_active_alerts_rotate():
    comp = Compositor()
    w = make_widget(alerts=[
        {"entity": "sensor.a", "condition": "x > 0",
         "symbol": "battery_low.ppm", "text": "Alert A"},
        {"entity": "sensor.b", "condition": "x > 0",
         "symbol": "alert2.ppm", "text": "Alert B"},
    ])
    w._results["sensor.a"] = ok(10)
    w._results["sensor.b"] = ok(20)

    frame_a = comp.compose([w], 0.0)   # slot 0
    frame_b = comp.compose([w], 2.1)   # slot 1 (after duration)
    assert frame_a != frame_b, "alerts should rotate between slots"


def test_wants_animation_true_when_active():
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(30)
    assert w.wants_animation() is True


def test_wants_animation_false_when_inactive():
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(80)
    assert w.wants_animation() is False


def test_wants_animation_false_when_no_data():
    w = make_widget()
    assert w.wants_animation() is False


def test_wants_animation_true_when_entity_error():
    w = make_widget()
    w._results["sensor.battery_capacity"] = error()
    assert w.wants_animation() is True


def test_wants_animation_true_when_entity_unusable():
    w = make_widget()
    w._results["sensor.battery_capacity"] = unusable()
    assert w.wants_animation() is True


def test_multiple_offline_alerts_want_animation_and_rotate():
    comp = Compositor()
    w = make_widget(alerts=[
        {"entity": "sensor.a", "condition": "x > 0",
         "symbol": "battery_low.ppm", "text": "Alert A"},
        {"entity": "sensor.b", "condition": "x > 0",
         "symbol": "alert2.ppm", "text": "Alert B"},
    ])
    w._results["sensor.a"] = error()
    w._results["sensor.b"] = unusable()
    assert w.wants_animation() is True

    frame_a = comp.compose([w], 0.0)   # slot 0: sensor.a offline
    frame_b = comp.compose([w], 2.1)   # slot 1: sensor.b offline
    assert frame_a != frame_b, "offline alerts should rotate between slots"


# ---------------------------------------------------------------------------
# Stale state: alerts never use grace
# ---------------------------------------------------------------------------


def test_stale_state_always_live():
    w = make_widget()
    assert w._stale_state() == "live"


# ---------------------------------------------------------------------------
# Subframe size follows segment
# ---------------------------------------------------------------------------


def test_subframe_size_follows_segment():
    seg = Segment("narrow", 10, 0, 29, 63)  # 20x64
    w = create_widget(widget_cfg(), seg)
    w._results["sensor.battery_capacity"] = ok(30)
    frame = w.render(0.0)
    assert len(frame) == 20 * 64 * 3


# ---------------------------------------------------------------------------
# no_alert_widget: fallback widget shown when no alert is active
# ---------------------------------------------------------------------------


def test_no_alert_widget_builds_simplebar():
    w = make_widget(no_alert_widget={
        "type": "simplebar",
        "segment": "bottom",
        "entity": "sensor.battery_capacity",
        "min": 0,
        "max": 100,
        "show_value": True,
    })
    assert w._no_alert_widget is not None
    assert w._no_alert_widget.segment.name == "bottom"


def test_render_black_when_no_alert_and_no_fallback():
    w = make_widget()
    w._results["sensor.battery_capacity"] = ok(80)  # condition false
    frame = w.render(0.0)
    assert all(b == 0 for b in frame)


def test_render_no_alert_widget_when_no_alert_active():
    comp = Compositor()
    w = make_widget(no_alert_widget={
        "type": "simplebar",
        "segment": "bottom",
        "entity": "sensor.battery_capacity",
        "min": 0,
        "max": 100,
        "colour": [0, 255, 0],
        "outline": False,
        "brightness": 255,
        "brightness_gradient": [],
    })
    # Nested widget updated directly (as sync_widgets would via fetch plan)
    w._no_alert_widget.update(EntityResult("ok", value=80, unit="%"))
    # No alert active (80 > 45): fallback widget renders
    frame = comp.compose([w], 0.0)
    assert not all(b == 0 for b in frame), "fallback widget should render"


def test_render_alert_takes_precedence_over_fallback():
    comp = Compositor()
    w = make_widget(no_alert_widget={
        "type": "simplebar",
        "segment": "bottom",
        "entity": "sensor.battery_capacity",
        "min": 0,
        "max": 100,
        "colour": [0, 255, 0],
        "outline": False,
        "brightness": 255,
        "brightness_gradient": [],
    })
    # Alert active (30 <= 45): should show alert symbol, not fallback bar
    w._results["sensor.battery_capacity"] = ok(30)
    frame = comp.compose([w], 0.0)
    # Alert symbol pixels (red/orange from battery_low.ppm) should be present
    found_colour = False
    for y in range(64):
        for x in range(64):
            i = (y * 64 + x) * 3
            r, g, b = frame[i], frame[i + 1], frame[i + 2]
            if r > 100 and g < 100 and b < 100:  # reddish
                found_colour = True
                break
        if found_colour:
            break
    assert found_colour, "alert symbol should render when active"


def test_update_routes_to_no_alert_widget():
    comp = Compositor()
    w = make_widget(no_alert_widget={
        "type": "simplebar",
        "segment": "bottom",
        "entity": "sensor.battery_capacity",
        "min": 0,
        "max": 100,
        "colour": [0, 255, 0],
        "outline": False,
        "brightness": 255,
        "brightness_gradient": [],
    })
    # Nested widget updated directly (as sync_widgets would via fetch plan)
    w._no_alert_widget.update(EntityResult("ok", value=73, unit="%"))
    frame = comp.compose([w], 0.0)
    assert not all(b == 0 for b in frame), "fallback should render with data"


def test_wants_animation_from_no_alert_widget_ticker():
    seg_narrow = Segment("narrow", 0, 0, 19, 63)
    w = create_widget(widget_cfg(
        no_alert_widget={
            "type": "simplebar",
            "segment": "bottom",
            "entity": "sensor.x",
            "min": 0,
            "max": 100,
            "show_value": True,
        },
    ), seg_narrow)
    # Update the nested widget directly (as build_fetch_plan/sync would)
    w._no_alert_widget.update(EntityResult("ok", value=12.4, unit="°C"))
    # Ticker text "12.4°C" scrolls in narrow segment -> wants_animation True
    assert w.wants_animation() is True


def test_wants_animation_from_fallback_when_alert_inactive():
    seg_narrow = Segment("narrow", 0, 0, 19, 63)
    w = create_widget(widget_cfg(
        no_alert_widget={
            "type": "simplebar",
            "segment": "bottom",
            "entity": "sensor.x",
            "min": 0,
            "max": 100,
            "show_value": True,
        },
    ), seg_narrow)
    w._results["sensor.battery_capacity"] = ok(80)
    w._no_alert_widget.update(EntityResult("ok", value=12.4, unit="°C"))
    assert w.wants_animation() is True


def test_wants_animation_false_for_static_fallback_when_alert_inactive():
    w = make_widget(no_alert_widget={
        "type": "simplebar",
        "segment": "bottom",
        "entity": "sensor.x",
        "min": 0,
        "max": 100,
        "show_value": True,
    })
    w._results["sensor.battery_capacity"] = ok(80)
    w._no_alert_widget.update(EntityResult("ok", value=73, unit="%"))
    assert w.wants_animation() is False


def test_wants_animation_evaluates_condition_once_on_error():
    w = make_widget()
    calls = []

    def raising(value):
        calls.append(value)
        raise alert_mod.ConditionError("boom")

    w.alerts[0]["condition"] = raising
    w._results["sensor.battery_capacity"] = ok(30)
    assert w.wants_animation() is False
    assert calls == [30]


def test_fetch_entities_returns_only_alert_entities():
    w = make_widget(no_alert_widget={
        "type": "simplebar",
        "segment": "bottom",
        "entity": "sensor.fallback",
        "min": 0,
        "max": 100,
    })
    # Alert's fetch_entities covers only its own alerts;
    # no_alert_widget entities are discovered by build_fetch_plan.
    assert w.fetch_entities() == ["sensor.battery_capacity"]



# ---------------------------------------------------------------------------
# Symbol directories: stem lookup, resolution selection, show_text
# ---------------------------------------------------------------------------


def write_ppm(path: Path, w: int, h: int, colour) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = f"P6\n{w} {h}\n255\n".encode("ascii")
    path.write_bytes(header + bytes(colour) * (w * h))


def test_symbol_stem_and_ppm_forms_both_load():
    for ref in ("battery_low", "battery_low.ppm"):
        w = make_widget(alerts=[{
            "entity": "sensor.x", "condition": "x > 0",
            "symbol": ref, "text": "Low",
        }])
        assert w.alerts[0]["symbol"].name == "battery_low"


def test_symbol_set_selects_largest_fitting_resolution():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for size in (8, 16, 24, 32, 64):
            write_ppm(root / "multi" / f"{size}x{size}.ppm",
                      size, size, (size, 0, 0))
        old = alert_mod.SYMBOLS_DIR
        alert_mod.SYMBOLS_DIR = root
        try:
            symbols = alert_mod.load_symbol("multi")
            assert symbols.select(64, 64).width == 64
            assert symbols.select(64, 21).width == 16  # 24-1 > 21
            assert symbols.select(64, 23).width == 24  # height tol 1
            assert symbols.select(23, 23).width == 24  # width tol 1
            assert symbols.select(30, 30).width == 32  # tol 2
            assert symbols.select(29, 29).width == 24  # 32-2 > 29
            assert symbols.select(4, 4).width == 8    # none fits: smallest
        finally:
            alert_mod.SYMBOLS_DIR = old


def test_render_selects_resolution_by_box():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_ppm(root / "multi" / "16x16.ppm", 16, 16, (255, 0, 0))
        write_ppm(root / "multi" / "64x64.ppm", 64, 64, (0, 0, 255))
        old = alert_mod.SYMBOLS_DIR
        alert_mod.SYMBOLS_DIR = root
        try:
            cfg = widget_cfg(alerts=[{
                "entity": "sensor.battery_capacity",
                "condition": "x > 0",
                "symbol": "multi",
                "text": "Battery low!",
            }])
            comp = Compositor()

            w = create_widget(cfg, SEG)
            w._results["sensor.battery_capacity"] = ok(1)
            frame = comp.compose([w], 5.0)
            pixels = {frame[i:i + 3] for i in range(0, len(frame), 3)}
            assert bytes((255, 0, 0)) in pixels  # 16x16 fits upper third
            assert bytes((0, 0, 255)) not in pixels
            assert bytes((255, 255, 255)) in pixels  # text shown

            cfg_hidden = widget_cfg(alerts=[{
                "entity": "sensor.battery_capacity",
                "condition": "x > 0",
                "symbol": "multi",
                "text": "Battery low!",
                "show_text": False,
            }])
            w2 = create_widget(cfg_hidden, SEG)
            w2._results["sensor.battery_capacity"] = ok(1)
            frame2 = comp.compose([w2], 5.0)
            pixels2 = {frame2[i:i + 3] for i in range(0, len(frame2), 3)}
            assert bytes((0, 0, 255)) in pixels2  # 64x64 uses whole segment
            assert bytes((255, 0, 0)) not in pixels2
            assert bytes((255, 255, 255)) not in pixels2  # no text
        finally:
            alert_mod.SYMBOLS_DIR = old


def test_show_text_rejects_non_bool():
    try:
        make_widget(alerts=[{
            "entity": "sensor.x", "condition": "x > 0",
            "symbol": "battery_low", "text": "Low",
            "show_text": "no",
        }])
    except ValueError:
        pass
    else:
        assert False, "expected ValueError for non-bool show_text"


def test_load_symbol_rejects_unsafe_names():
    for name in ("../battery_low", "../battery_low.ppm", "/etc/passwd",
                 "battery_low/../alert", "battery_low/alert", "..", ".",
                 "..\\battery_low", "battery_low\n"):
        try:
            alert_mod.load_symbol(name)
        except ValueError as exc:
            assert "invalid symbol name" in str(exc), name
        else:
            assert False, f"expected ValueError for unsafe symbol {name!r}"


def test_load_symbol_rejects_symlink_escape():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "symbols"
        outside = Path(tmp) / "outside"
        root.mkdir()
        write_ppm(outside / "16x16.ppm", 16, 16, (255, 0, 0))
        (root / "escape").symlink_to(outside, target_is_directory=True)
        old = alert_mod.SYMBOLS_DIR
        alert_mod.SYMBOLS_DIR = root
        try:
            try:
                alert_mod.load_symbol("escape")
            except ValueError as exc:
                assert "invalid symbol name" in str(exc)
            else:
                assert False, "expected ValueError for symlink escape"
        finally:
            alert_mod.SYMBOLS_DIR = old


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
