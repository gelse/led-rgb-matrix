"""Tests for the freely programmable custom widget (issue #4).

Covers config validation, module loading/contract errors, entity wiring,
render/values contract, animation, error/grace fallback, and hot reload.
"""

import io
import logging
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from helpers import FakeClient, captured_logs  # noqa: E402
from led_matrix_ha_display import custom as custom_mod  # noqa: E402
from led_matrix_ha_display.compositor import Compositor  # noqa: E402
from led_matrix_ha_display.custom import (  # noqa: E402
    CustomHub,
    CustomLoadError,
    DisplayValue,
    EntitySpec,
    compute_values,
    normalize_entity_specs,
    resolve_source,
)
from led_matrix_ha_display.fetcher import build_fetch_plan  # noqa: E402
from led_matrix_ha_display.ha_client import (  # noqa: E402
    EntityResult,
    ForecastDay,
    ForecastResult,
    HomeAssistantClient,
)
from led_matrix_ha_display.segments import Segment  # noqa: E402
from led_matrix_ha_display.store import InMemoryStore  # noqa: E402
from led_matrix_ha_display.sync import sync_widgets  # noqa: E402
from led_matrix_ha_display.validation import validate  # noqa: E402
from led_matrix_ha_display.widgets import (  # noqa: E402
    CustomWidgetBuildError,
    build_widgets,
    create_widget,
)
from led_matrix_ha_display.widgets import base as widgets_base  # noqa: E402
from led_matrix_ha_display.widgets.custom import CustomWidget  # noqa: E402
from led_matrix_ha_display.widgets.slideshow import Slideshow  # noqa: E402

GOOD_GLOBAL = {"ha_url": "http://homeassistant.local:8123",
               "ha_token": "tok", "update_interval": 30}
SEG = Segment("main", 0, 0, 7, 7)   # 8x8 → 192-byte frames

BASIC_WIDGET = '''\
class W:
    version = 1

    def __init__(self, width, height, params):
        self.width = width
        self.height = height
        self.params = params
        self.calls = 0

    def entities(self):
        return [{"entity_id": "sensor.x"}]

    def render(self, values, t):
        self.calls += 1
        frame = bytearray(self.width * self.height * 3)
        frame[0] = int(values[0].value or 0) if values[0].kind == "ok" else 9
        frame[1] = self.version
        frame[2] = self.calls
        return bytes(frame)
'''


@contextmanager
def temp_project():
    """Temporary working directory containing config/widgets."""
    old = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        os.chdir(root)
        (root / "config" / "widgets").mkdir(parents=True)
        try:
            yield root
        finally:
            os.chdir(old)


def write_widget(root: Path, relative: str, text: str,
                 bump: int = 1) -> Path:
    path = root / "config" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    # Force a distinct nanosecond mtime so reload polls always see changes.
    mtime = time.time_ns() + bump * 1_000_000_000
    os.utime(path, ns=(mtime, mtime))
    return path


def custom_display(**overrides):
    cfg = {"type": "custom", "segment": "main",
           "source": "widgets/w.py", "class": "W"}
    cfg.update(overrides)
    return {
        "segments": [{"name": "main", "top_left": [0, 0],
                      "bottom_right": [7, 7]}],
        "widgets": [cfg],
    }


def make_widget(cfg=None, segment=SEG, hub=None, **kwargs):
    [widget] = build_widgets(
        [cfg or custom_display()["widgets"][0]], [segment],
        custom_hub=hub, **kwargs,
    )
    return widget


def ok(value, unit="%", attributes=None):
    return EntityResult("ok", value=value, unit=unit,
                        attributes=attributes)


def patched_now(start=1000.0):
    state = {"now": start}
    original = widgets_base._now

    class _Ctx:
        def __enter__(self):
            widgets_base._now = lambda: state["now"]
            return state

        def __exit__(self, *exc):
            widgets_base._now = original

    return _Ctx()


def dimension_error_problem(exc):
    return [p.format() for p in exc.problems]


# ---------------------------------------------------------------------------
# Path resolution + config validation
# ---------------------------------------------------------------------------


def test_resolve_source_accepts_relative_py_under_config():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        assert resolve_source("widgets/w.py") == (
            root / "config" / "widgets" / "w.py"
        ).resolve()


def test_resolve_source_rejects_bad_paths():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        write_widget(root, "widgets/w.txt", "x")
        for bad in ("", "/tmp/abs.py", "widgets/w.txt",
                    "../outside.py", "widgets/../../outside.py"):
            try:
                resolve_source(bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"expected ValueError for {bad!r}")


def test_validate_valid_custom_config():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        settings, segments, widgets, problems = validate(
            dict(GOOD_GLOBAL),
            custom_display(params={"colour": [0, 255, 0]}),
        )
        assert problems == [], [p.format() for p in problems]
        assert len(widgets) == 1


def test_validate_custom_field_errors_are_explained():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        cases = [
            ({"source": "/abs/w.py"}, "must be a relative path"),
            ({"source": "widgets/w.txt"}, "must point to a .py file"),
            ({"source": "../outside.py"}, "resolves outside config/"),
            ({"source": "widgets/missing.py"}, "not found under config/"),
            ({"class": "not valid"}, "valid Python class name"),
            ({"class": "class"}, "valid Python class name"),
            ({"params": []}, "must be a JSON object"),
        ]
        for overrides, needle in cases:
            display = custom_display(**overrides)
            _, _, _, problems = validate(dict(GOOD_GLOBAL), display)
            msgs = [p.format() for p in problems]
            assert any(needle in m and "widgets[0]" in m for m in msgs), (
                overrides, msgs
            )


def test_validate_custom_required_keys_and_unknown_key():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        display = custom_display()
        del display["widgets"][0]["source"]
        display["widgets"][0]["extra"] = 1
        _, _, _, problems = validate(dict(GOOD_GLOBAL), display)
        msgs = [p.format() for p in problems]
        assert any('missing required key "source"' in m for m in msgs), msgs
        assert any('unknown key "extra"' in m for m in msgs), msgs


def test_validate_one_widget_class_per_file():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET + """
class Other:
    pass
""")
        display = {
            "segments": [
                {"name": "left", "top_left": [0, 0],
                 "bottom_right": [7, 7]},
                {"name": "right", "top_left": [8, 0],
                 "bottom_right": [15, 7]},
            ],
            "widgets": [
                {"type": "custom", "segment": "left",
                 "source": "widgets/w.py", "class": "W"},
                {"type": "custom", "segment": "right",
                 "source": "widgets/w.py", "class": "Other"},
            ],
        }
        _, _, _, problems = validate(dict(GOOD_GLOBAL), display)
        msgs = [p.format() for p in problems]
        assert any("one widget class per file" in m
                   and "widgets[1]" in m for m in msgs), msgs


# ---------------------------------------------------------------------------
# Startup contract errors (explained configuration errors)
# ---------------------------------------------------------------------------


def build_error_messages(code: str, **cfg_overrides):
    with temp_project() as root:
        write_widget(root, "widgets/w.py", code)
        cfg = custom_display()["widgets"][0]
        cfg.update(cfg_overrides)
        try:
            build_widgets([cfg], [SEG])
        except CustomWidgetBuildError as exc:
            return dimension_error_problem(exc)
        raise AssertionError("expected CustomWidgetBuildError")


def test_startup_syntax_error_reported_as_config_error():
    msgs = build_error_messages("class W(:\n    pass\n")
    assert len(msgs) == 1
    assert "config/display.json → widgets[0]:" in msgs[0]
    assert "SyntaxError" in msgs[0]
    assert "previous version keeps running" in msgs[0]


def test_startup_class_and_contract_errors():
    cases = [
        ("x = 1\n", "not found in custom widget file"),
        ("W = 5\n", "is not a class"),
        ("""\
class W:
    def __init__(self, width, height, params):
        raise RuntimeError("ctor boom")
    def entities(self): return []
    def render(self, values, t): return b""
""", "ctor boom"),
        ("""\
class W:
    def __init__(self, width, height, params): pass
    def render(self, values, t): return b""
""", "no callable entities()"),
        ("""\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return []
""", "no callable render()"),
        ("""\
class W:
    def __init__(self, width, height, params): pass
    wants_animation = True
    def entities(self): return []
    def render(self, values, t): return b""
""", "non-callable wants_animation"),
        ("""\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return ()
    def render(self, values, t): return b""
""", "must return a list"),
        ("""\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return [{"entity_id": "sensor.x", "bogus": 1}]
    def render(self, values, t): return b""
""", "unknown key"),
        ("""\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return [{"entity_id": "sensor.x", "attribute": "a"}]
    def render(self, values, t): return b""
""", "only allowed when source"),
        ("""\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return [{"entity_id": "sensor.x", "source": "attribute"}]
    def render(self, values, t): return b""
""", "non-empty string when source"),
    ]
    for code, needle in cases:
        msgs = build_error_messages(code)
        assert any(needle in m for m in msgs), (needle, msgs)
    # duplicate entity configuration
    msgs = build_error_messages("""\
class W:
    def __init__(self, width, height, params): pass
    def entities(self):
        return [{"entity_id": "sensor.x"}, {"entity_id": "sensor.x"}]
    def render(self, values, t): return b""
""")
    assert any("duplicates an earlier entity" in m for m in msgs), msgs


def test_startup_errors_aggregate_across_entries_and_execute_file_once():
    with temp_project() as root:
        src = root / "config" / "widgets" / "w.py"
        marker = root / "imports.txt"
        src.write_text("""\
from pathlib import Path
with Path("imports.txt").open("a") as fh:
    fh.write("import\\n")
class W:
    def __init__(self, width, height, params):
        raise RuntimeError("bad class")
    def entities(self): return []
    def render(self, values, t): return b""
""", encoding="utf-8")
        display = custom_display()
        display["segments"][0]["bottom_right"] = [3, 3]
        display["segments"].append(
            {"name": "second", "top_left": [4, 0], "bottom_right": [7, 7]}
        )
        second = dict(display["widgets"][0], segment="second")
        display["widgets"].append(second)
        try:
            build_widgets(display["widgets"], [
                Segment("main", 0, 0, 3, 3),
                Segment("second", 4, 0, 7, 7),
            ])
        except CustomWidgetBuildError as exc:
            msgs = dimension_error_problem(exc)
        else:
            raise AssertionError("expected build error")
        assert len(msgs) == 2, msgs
        assert all("widgets[" in m and "bad class" in m for m in msgs), msgs
        assert marker.read_text(encoding="utf-8").count("import") == 1


# ---------------------------------------------------------------------------
# Constructor context, instances and values
# ---------------------------------------------------------------------------


def test_constructor_gets_content_rect_and_params_separate_instances():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.width = width
        self.height = height
        self.params = params
    def entities(self): return []
    def render(self, values, t):
        return bytes(self.width * self.height * 3)
""")
        cfg = custom_display()["widgets"][0]
        seg = Segment("main", 0, 0, 63, 63, outline_size=2)
        hub = CustomHub()
        [a, b] = build_widgets(
            [dict(cfg), dict(cfg, params={"k": 1})], [seg], custom_hub=hub
        )
        assert (a.width, a.height) == (60, 60)
        assert a._instance.params == {}
        assert b._instance.params == {"k": 1}
        assert a._instance is not b._instance
        assert type(a._instance) is type(b._instance)


def test_default_params_is_empty_dict():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        widget = make_widget()
        assert widget._instance.params == {}


def test_values_shape_and_persistence_zero_entity_initial_paint():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.draws = 0
    def entities(self): return []
    def render(self, values, t):
        self.draws += 1
        return bytes([self.draws, int(t)] + [0] * 190)
""")
        widget = make_widget()
        # Zero entities: ready immediately, forces initial paint.
        assert widget.wants_animation() is True
        frame1 = widget.render(1.0)
        assert frame1[0] == 1 and frame1[1] == 1 and len(frame1) == 192
        assert widget.wants_animation() is False
        assert widget.render(2.0) is frame1  # no animation, cached
        widget._dirty = True
        frame2 = widget.render(2.0)
        assert frame2[0] == 2  # same instance persisted between calls


def test_first_render_waits_for_all_declared_entities():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.calls = 0
    def entities(self):
        return [{"entity_id": "sensor.x"}, {"entity_id": "sensor.y"}]
    def render(self, values, t):
        self.calls += 1
        b = bytearray(192)
        b[0] = len(values)
        return bytes(b)
""")
        widget = make_widget()
        blank = widget.render(0.0)
        assert blank == bytes(192) and widget._instance.calls == 0
        widget.update(ok(1), key="state:sensor.x")
        assert widget.render(0.0) == bytes(192)
        assert widget._instance.calls == 0
        widget.update(ok(2), key="state:sensor.y")
        frame = widget.render(0.0)
        assert frame[0] == 2 and widget._instance.calls == 1


def test_values_order_fields_and_attribute_extraction():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.seen = None
    def entities(self):
        return [
            {"entity_id": "sensor.x"},
            {"entity_id": "sensor.x", "source": "attribute",
             "attribute": "level"},
            {"entity_id": "sensor.y"},
        ]
    def render(self, values, t):
        self.seen = values
        return bytes(self.width * self.height * 3)
""")
        widget = make_widget()
        assert widget.fetch_entities() == ["sensor.x", "sensor.y"]
        attrs = {"level": 42, "unit_of_measurement": "%"}
        widget.update(ok(7), key="state:sensor.x")
        # same entity state carries attributes; attribute value uses them
        widget._results["state:sensor.x"] = ok(7, attributes=attrs)
        widget.update(ok(3, unit="°C"), key="state:sensor.y")
        widget.render(0.0)
        values = widget._instance.seen
        assert [v.entity_id for v in values] == [
            "sensor.x", "sensor.x", "sensor.y"
        ]
        assert values[0] == DisplayValue(
            "sensor.x", "state", None, "ok", 7.0, "%", ""
        )
        assert values[1] == DisplayValue(
            "sensor.x", "attribute", "level", "ok", 42.0, "%", ""
        )
        assert values[2].value == 3.0 and values[2].unit == "°C"


def test_compute_values_unusable_and_attribute_edge_cases():
    specs = (
        EntitySpec("sensor.x"),
        EntitySpec("sensor.x", "attribute", "missing"),
        EntitySpec("sensor.x", "attribute", "label"),
        EntitySpec("sensor.x", "attribute", "flag"),
        EntitySpec("sensor.x", "attribute", "code"),
        EntitySpec("sensor.y"),
    )
    results = {
        "state:sensor.x": ok(5, attributes={
            "label": "text", "flag": True, "code": "12.5",
        }),
        "state:sensor.y": EntityResult("unusable", detail="gone"),
    }
    values = compute_values(specs, results)
    assert values[0].kind == "ok" and values[0].value == 5.0
    assert values[1].kind == "unusable" and values[1].value is None
    assert "no attribute" in values[1].detail
    assert values[2].kind == "unusable" and "not numeric" in values[2].detail
    assert values[3].kind == "unusable" and "not numeric" in values[3].detail
    # numeric strings are accepted; unit comes from the attributes
    assert values[4].kind == "ok" and values[4].value == 12.5
    assert values[5].kind == "unusable" and values[5].detail == "gone"
    # state unusable from a non-numeric state can still provide attributes
    results["state:sensor.x"] = EntityResult(
        "unusable", detail="state is 'on'",
        attributes={"code": "7"},
    )
    values = compute_values(specs[:5] + (EntitySpec("sensor.y"),), {
        **results, "state:sensor.y": ok(1),
    })
    assert values[0].kind == "unusable"
    assert values[4].kind == "ok" and values[4].value == 7.0
    # missing entity result means not ready yet
    assert compute_values(specs, {"state:sensor.x": ok(1)}) is None
    # 404/unusable with no attributes dict stays unusable for attribute
    only_attr = (EntitySpec("sensor.x", "attribute", "level"),)
    values = compute_values(only_attr, {
        "state:sensor.x": EntityResult("unusable", detail="HTTP 404"),
    })
    assert values[0].kind == "unusable"
    assert "HTTP 404" in values[0].detail


def test_entity_spec_normalization_errors():
    good = normalize_entity_specs([{"entity_id": "sensor.x"}])
    assert good == (EntitySpec("sensor.x"),)
    bad_inputs = [
        "not a list",
        [1],
        [{"entity_id": "Sensor X"}],
        [{"entity_id": "sensor.x", "source": "history"}],
        [{"entity_id": "sensor.x", "source": "attribute"}],
        [{"entity_id": "sensor.x", "attribute": "a"}],
        [{"entity_id": "sensor.x", "source": "attribute",
          "attribute": "a", "extra": 1}],
    ]
    for bad in bad_inputs:
        try:
            normalize_entity_specs(bad)
        except CustomLoadError:
            pass
        else:
            raise AssertionError(f"expected CustomLoadError for {bad!r}")


def test_render_output_normalisation_and_invalid_returns():
    for code, must_contain in [
        ("return 123", "must return bytes"),
        ("return bytes(10)", "expected 192"),
        ("return bytearray(192)", None),
        ("return memoryview(bytes(192))", None),
    ]:
        with temp_project() as root:
            write_widget(root, "widgets/w.py", f"""\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return []
    def render(self, values, t):
        {code}
""")
            widget = make_widget()
            if must_contain is None:
                frame = widget.render(0.0)
                assert frame == bytes(192), code
            else:
                with captured_logs("led_matrix_ha_display.widgets.custom") as recs:
                    frame = widget.render(0.0)
                assert any(must_contain in r.getMessage() for r in recs), [
                    r.getMessage() for r in recs
                ]
                # invalid output enters error state: error sprite frame
                assert frame != bytes(192)


# ---------------------------------------------------------------------------
# Fetch plan integration + attributes from REST payload
# ---------------------------------------------------------------------------


def test_fetch_plan_uses_one_state_key_per_unique_entity():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params): pass
    def entities(self):
        return [
            {"entity_id": "sensor.x"},
            {"entity_id": "sensor.x", "source": "attribute",
             "attribute": "level"},
            {"entity_id": "sensor.y"},
        ]
    def render(self, values, t): return bytes(192)
""")
        widget = make_widget()
        client = FakeClient()
        plan = build_fetch_plan([widget], [custom_display()["widgets"][0]],
                                client)
        assert [key for key, _ in plan.requests] == [
            "state:sensor.x", "state:sensor.y"
        ]
        assert [key for key, _ in plan.targets] == [
            "state:sensor.x", "state:sensor.y"
        ]
        FetcherStore = InMemoryStore()
        for key, request in plan.requests:
            FetcherStore.put(key, request())
        assert client.calls == [("value", "sensor.x"),
                                ("value", "sensor.y")]
        sync_widgets(FetcherStore, plan.targets)
        assert widget._results["state:sensor.x"].kind == "ok"


def test_ha_client_parses_attributes_from_state_response():
    payload = (b'{"state": "73.0", "attributes": '
               b'{"unit_of_measurement": "%", "level": 42}}')

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return payload

    import urllib.request
    previous = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=10: Resp()
    try:
        client = HomeAssistantClient("http://ha.local:8123", "tok")
        result = client.get_value("sensor.x")
    finally:
        urllib.request.urlopen = previous
    assert result.kind == "ok" and result.value == 73.0
    assert result.unit == "%"
    assert result.attributes == {
        "unit_of_measurement": "%", "level": 42
    }


def test_custom_works_as_alert_no_alert_widget_fallback():
    from led_matrix_ha_display.text import configure_font, DRIVER_SUBMODULE_PATH
    project_root = Path(__file__).resolve().parent.parent
    configure_font(project_root / DRIVER_SUBMODULE_PATH)
    try:
        with temp_project() as root:
            write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.width = width
        self.height = height
    def entities(self): return [{"entity_id": "sensor.x"}]
    def render(self, values, t):
        b = bytearray(self.width * self.height * 3)
        b[0] = int(values[0].value or 0) if values[0].kind == "ok" else 0
        return bytes(b)
""")
            alert_cfg = {
                "type": "alert", "segment": "main",
                "display_duration": 2,
                "alerts": [{"entity": "sensor.alert",
                            "condition": "x > 0",
                            "symbol": "battery_low",
                            "text": "Low"}],
                "no_alert_widget": {
                    "type": "custom", "source": "widgets/w.py",
                    "class": "W",
                },
            }
            hub = CustomHub()
            [widget] = build_widgets([alert_cfg], [SEG], custom_hub=hub)
            fallback = widget._no_alert_widget
            assert isinstance(fallback, CustomWidget)
            plan = build_fetch_plan([widget], [alert_cfg], FakeClient())
            assert sorted(k for k, _ in plan.requests) == [
                "state:sensor.alert", "state:sensor.x"
            ]
            # Poll a reload of the shared file updates the nested instance too.
            old = fallback._instance
            write_widget(root, "widgets/w.py", reload_widget_code(2), bump=2)
            assert hub.poll() is True
            assert fallback._instance is not old
    finally:
        configure_font()


def test_main_reports_custom_startup_error_as_configuration_error():
    import io
    from contextlib import redirect_stderr
    from led_matrix_ha_display import main as main_mod

    with temp_project() as root:
        write_widget(root, "widgets/w.py", "class W(:\n    pass\n")
        display = custom_display()
        originals = (main_mod.load_global_config,
                     main_mod.load_display_config,
                     main_mod.configure_font,
                     logging.basicConfig)
        main_mod.load_global_config = lambda: dict(GOOD_GLOBAL)
        main_mod.load_display_config = lambda: display
        main_mod.configure_font = lambda: None
        logging.basicConfig = lambda **kwargs: None
        stderr = io.StringIO()
        try:
            with redirect_stderr(stderr):
                code = main_mod.main()
        finally:
            (main_mod.load_global_config, main_mod.load_display_config,
             main_mod.configure_font, logging.basicConfig) = originals
        message = stderr.getvalue()
        assert code == 1
        assert "configuration error:" in message
        assert "widgets[0]" in message
        assert "SyntaxError" in message
        assert "nothing displayed" in message
        assert "Traceback" not in message


def test_custom_works_as_slideshow_child():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.params = params
    def entities(self): return [{"entity_id": "sensor.x"}]
    def render(self, values, t):
        b = bytearray(self.width * self.height * 3)
        b[0] = int(values[0].value or 0) if values[0].kind == "ok" else 0
        return bytes(b)
""")
        child = dict(custom_display()["widgets"][0], segment="main")
        slideshow_cfg = {"type": "slideshow", "segment": "main",
                         "content": [child]}
        [slideshow] = build_widgets([slideshow_cfg], [SEG])
        assert isinstance(slideshow, Slideshow)
        assert isinstance(slideshow.children[0], CustomWidget)
        plan = build_fetch_plan([slideshow], [slideshow_cfg], FakeClient())
        assert [k for k, _ in plan.requests] == ["state:sensor.x"]


# ---------------------------------------------------------------------------
# Animation
# ---------------------------------------------------------------------------


def test_wants_animation_drives_repeated_render_with_advancing_time():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.times = []
    def entities(self): return []
    def wants_animation(self): return True
    def render(self, values, t):
        self.times.append(t)
        b = bytearray(192)
        b[0] = int(t) % 256
        return bytes(b)
""")
        widget = make_widget()
        assert widget.wants_animation() is True
        f1 = widget.render(1.0)
        f2 = widget.render(2.0)
        assert f1 != f2
        assert widget._instance.times == [1.0, 2.0]


# ---------------------------------------------------------------------------
# Error / stale-while-error / recovery
# ---------------------------------------------------------------------------


def test_unusable_passed_to_renderer_no_error_grace():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.kinds = []
    def entities(self): return [{"entity_id": "sensor.x"}]
    def render(self, values, t):
        self.kinds.append((values[0].kind, values[0].value))
        b = bytearray(192)
        b[0] = 7
        return bytes(b)
""")
        widget = make_widget()
        widget.update(EntityResult("unusable", detail="unknown"),
                      key="state:sensor.x")
        with captured_logs("led_matrix_ha_display.widgets.custom") as recs:
            frame = widget.render(0.0)
        assert frame[0] == 7
        assert widget._instance.kinds == [("unusable", None)]
        assert recs == []


def test_fetch_error_grace_dim_expiry_sprite_and_recovery_logs():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        with patched_now() as clock:
            with captured_logs("led_matrix_ha_display.widgets.custom") as recs:
                widget = make_widget(stale_after=120.0,
                                     stale_brightness=128.0)
                widget.update(ok(40), key="state:sensor.x")
                good = widget.render(0.0)
                assert good[0] == 40
                calls = widget._instance.calls
                widget.update(EntityResult("error", detail="boom"),
                              key="state:sensor.x")
                # During grace: renderer skipped, last good frame dimmed.
                clock["now"] += 10
                grace = widget.render(1.0)
                assert widget._instance.calls == calls
                assert grace == bytes(b * 128 // 255 for b in good)
                assert widget.wants_animation() is True
                # After grace: ❌ sprite (red channel present), renderer still
                # not called.
                clock["now"] += 200
                expired = widget.render(2.0)
                assert expired != grace
                assert any(expired)  # non-black ❌ sprite
                assert widget._instance.calls == calls
                assert widget.wants_animation() is False
                # Recovery on a fresh OK value.
                widget.update(ok(60), key="state:sensor.x")
                recovered = widget.render(3.0)
                assert recovered[0] == 60
                assert widget._instance.calls == calls + 1
                warnings = [r for r in recs
                            if r.levelno == logging.WARNING]
                infos = [r for r in recs if r.levelno == logging.INFO]
                assert len(warnings) == 1
                assert "fetch error for sensor.x: boom" in warnings[0].getMessage()
                assert 'segment "main"' in warnings[0].getMessage()
                assert "W" in warnings[0].getMessage()
                assert len(infos) == 1 and "value available again" in (
                    infos[0].getMessage()
                )


def test_stale_after_zero_shows_error_immediately():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", BASIC_WIDGET)
        with patched_now() as clock:
            widget = make_widget(stale_after=0.0)
            widget.update(ok(40), key="state:sensor.x")
            good = widget.render(0.0)
            calls = widget._instance.calls
            widget.update(EntityResult("error", detail="boom"),
                          key="state:sensor.x")
            frame = widget.render(1.0)
            assert frame != good
            assert widget._instance.calls == calls
            assert widget.wants_animation() is False


def test_render_failure_enters_grace_retries_only_on_fresh_values():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.calls = 0
        self.fail = True
    def entities(self): return [{"entity_id": "sensor.x"}]
    def render(self, values, t):
        self.calls += 1
        if self.fail:
            raise ValueError("draw boom")
        b = bytearray(192)
        b[0] = int(values[0].value or 0)
        return bytes(b)
""")
        with patched_now() as clock:
            with captured_logs("led_matrix_ha_display.widgets.custom") as recs:
                widget = make_widget(stale_after=120.0)
                widget.update(ok(10), key="state:sensor.x")
                widget._instance.fail = False
                good = widget.render(0.0)
                widget._instance.fail = True
                # New data triggers retry; renderer raises -> grace, log once.
                widget.update(ok(20), key="state:sensor.x")
                calls = widget._instance.calls
                frame = widget.render(1.0)
                assert frame == bytes(b * 128 // 255 for b in good)
                assert widget._instance.calls == calls + 1
                # During grace wants_animation keeps animating but no retry.
                assert widget.wants_animation() is True
                clock["now"] += 10
                frame2 = widget.render(2.0)
                assert frame2 == frame
                assert widget._instance.calls == calls + 1
                warnings = [r for r in recs
                            if r.levelno == logging.WARNING]
                assert len(warnings) == 1
                assert "render failed: ValueError: draw boom" in (
                    warnings[0].getMessage()
                )
                # After expiry the error frame is shown; wants_animation
                # returns true one last time to force that frame, then false.
                clock["now"] += 200
                assert widget.wants_animation() is True
                expired = widget.render(3.0)
                assert expired != frame
                assert widget.wants_animation() is False
                assert widget._instance.calls == calls + 1
                # Fresh values allow a retry; success logs recovery.
                widget._instance.fail = False
                widget.update(ok(30), key="state:sensor.x")
                recovered = widget.render(4.0)
                assert recovered[0] == 30
                assert widget._instance.calls == calls + 2
                infos = [r for r in recs if r.levelno == logging.INFO]
                assert len(infos) == 1 and "value available again" in (
                    infos[0].getMessage()
                )


def test_wants_animation_exception_is_caught_and_logged():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return []
    def wants_animation(self): raise RuntimeError("anim boom")
    def render(self, values, t): return bytes(192)
""")
        widget = make_widget()
        assert widget.render(0.0) == bytes(192)  # first dirty paint
        with captured_logs("led_matrix_ha_display.widgets.custom") as recs:
            # Now checking animation raises: caught, logged, error state.
            assert widget.wants_animation() is True
            frame = widget.render(1.0)
            assert frame != bytes(192)
            assert widget.wants_animation() is False
        warnings = [r for r in recs if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "anim boom" in warnings[0].getMessage()


# ---------------------------------------------------------------------------
# Reload
# ---------------------------------------------------------------------------


def reload_widget_code(version: int, entity: str = "sensor.x",
                       fail_check: bool = False) -> str:
    boom = ""
    if fail_check:
        boom = ('        if params.get("fail"):\n'
                '            raise RuntimeError("reload ctor boom")\n')
    return f"""\
class W:
    version = {version}
    def __init__(self, width, height, params):
{boom}        self.width = width
        self.height = height
        self.params = params
        self.calls = 0
    def entities(self): return [{{"entity_id": "{entity}"}}]
    def render(self, values, t):
        self.calls += 1
        b = bytearray(self.width * self.height * 3)
        b[0] = self.version
        return bytes(b)
"""


def test_hub_poll_reloads_successfully_updates_entities_and_resets_state():
    with temp_project() as root:
        src = write_widget(root, "widgets/w.py", reload_widget_code(1))
        cfg = custom_display()["widgets"][0]
        hub = CustomHub()
        [widget] = build_widgets([cfg], [SEG], custom_hub=hub)
        old_instance = widget._instance
        old_module = widget._module_name
        widget.update(ok(5), key="state:sensor.x")
        f1 = widget.render(0.0)
        assert f1[0] == 1 and old_instance.calls == 1

        # Unchanged file: no reload.
        assert hub.poll() is False

        write_widget(root, "widgets/w.py",
                     reload_widget_code(2, entity="sensor.y"), bump=2)
        assert hub.poll() is True
        assert widget._instance is not old_instance
        assert widget._instance.calls == 0
        assert widget.fetch_entities() == ["sensor.y"]
        assert widget._results == {}
        assert widget._ready() is False
        assert widget._subframe is None
        # Old module was dropped; new module registered.
        assert old_module not in sys.modules
        assert widget._module_name in sys.modules
        # New entity wiring rebuilt from the updated declaration.
        plan = build_fetch_plan([widget], [cfg], FakeClient())
        assert [k for k, _ in plan.requests] == ["state:sensor.y"]
        widget.update(ok(9), key="state:sensor.y")
        f2 = widget.render(0.0)
        assert f2[0] == 2 and widget._instance.calls == 1


def test_failed_reload_keeps_old_version_logs_once_and_retries_on_change():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", reload_widget_code(1))
        cfg = custom_display()["widgets"][0]
        hub = CustomHub()
        [widget] = build_widgets([cfg], [SEG], custom_hub=hub)
        widget.update(ok(5), key="state:sensor.x")
        assert widget.render(0.0)[0] == 1
        widget._instance.calls = 7  # persisted state sentinel
        old_instance = widget._instance

        with captured_logs("led_matrix_ha_display.custom") as recs:
            write_widget(root, "widgets/w.py", "class W(:\n", bump=2)
            assert hub.poll() is False
            # Same mtime: no retry, no second log.
            assert hub.poll() is False
            assert len([r for r in recs if r.levelno == logging.ERROR]) == 1
            msg = recs[0].getMessage()
            assert "reload failed" in msg and "SyntaxError" in msg
            assert 'segment "main"' in msg
        assert widget._instance is old_instance
        assert widget._instance.calls == 7
        assert widget._results["state:sensor.x"].value == 5

        # Next change to valid code reloads and recovers.
        write_widget(root, "widgets/w.py", reload_widget_code(3), bump=3)
        assert hub.poll() is True
        assert widget.render(0.0) == bytes(192)  # fresh state, waiting
        widget.update(ok(6), key="state:sensor.x")
        assert widget.render(0.0)[0] == 3


def test_failed_reload_is_all_or_nothing_per_file():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", reload_widget_code(1))
        seg1 = Segment("main", 0, 0, 7, 7)
        seg2 = Segment("other", 8, 0, 15, 7)
        cfg1 = custom_display()["widgets"][0]
        cfg2 = {"type": "custom", "segment": "other",
                "source": "widgets/w.py", "class": "W",
                "params": {"fail": True}}
        hub = CustomHub()
        widgets = build_widgets([cfg1, cfg2], [seg1, seg2], custom_hub=hub)
        w1, w2 = widgets
        old1, old2 = w1._instance, w2._instance
        w1.update(ok(1), key="state:sensor.x")
        w2.update(ok(2), key="state:sensor.x")
        assert w1.render(0.0)[0] == 1 and w2.render(0.0)[0] == 1
        old1.calls = old2.calls = 11

        with captured_logs("led_matrix_ha_display.custom") as recs:
            # New version fails for the second widget's params.
            write_widget(root, "widgets/w.py",
                         reload_widget_code(2, fail_check=True), bump=2)
            assert hub.poll() is False
            errors = [r for r in recs if r.levelno == logging.ERROR]
            assert len(errors) == 1
            assert "reload ctor boom" in errors[0].getMessage()
        # Both widgets keep the old version and state (all-or-nothing).
        assert w1._instance is old1 and w2._instance is old2
        assert w1._instance.calls == 11 and w2._instance.calls == 11
        assert w1._results["state:sensor.x"].value == 1
        assert w2._results["state:sensor.x"].value == 2

        # Fixed version succeeds for both.
        write_widget(root, "widgets/w.py", reload_widget_code(3), bump=3)
        assert hub.poll() is True
        assert w1._instance is not old1 and w2._instance is not old2
        assert w1.render(0.0) == bytes(192)  # waiting for fresh data
        w1.update(ok(1), key="state:sensor.x")
        w2.update(ok(2), key="state:sensor.x")
        assert w1.render(0.0)[0] == 3 and w2.render(0.0)[0] == 3


def test_reload_failure_during_entities_validation_is_all_or_nothing():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", reload_widget_code(1))
        cfg = custom_display()["widgets"][0]
        hub = CustomHub()
        [widget] = build_widgets([cfg], [SEG], custom_hub=hub)
        old = widget._instance
        with captured_logs("led_matrix_ha_display.custom") as recs:
            write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params): pass
    def entities(self): return [{"entity_id": "bad"}]
    def render(self, values, t): return b""
""", bump=2)
            assert hub.poll() is False
            errors = [r for r in recs if r.levelno == logging.ERROR]
            assert len(errors) == 1
            assert "not a valid Home Assistant entity id" in (
                errors[0].getMessage()
            )
        assert widget._instance is old


# ---------------------------------------------------------------------------
# weather_forecast source extension
# ---------------------------------------------------------------------------


def test_normalize_weather_forecast_valid_and_errors():
    specs = normalize_entity_specs([
        {"entity_id": "weather.home", "source": "weather_forecast"},
    ])
    assert specs == (
        EntitySpec("weather.home", "weather_forecast", None, "daily"),
    )
    specs = normalize_entity_specs([
        {"entity_id": "weather.home", "source": "weather_forecast",
         "forecast_type": "daily"},
    ])
    assert specs[0].forecast_type == "daily"
    bad_inputs = [
        [{"entity_id": "weather.home", "source": "weather_forecast",
          "forecast_type": "hourly"}],
        [{"entity_id": "weather.home", "source": "weather_forecast",
          "attribute": "temperature"}],
        [{"entity_id": "sensor.x", "forecast_type": "daily"}],
        [{"entity_id": "weather.home", "source": "weather_forecast"},
         {"entity_id": "weather.home", "source": "weather_forecast",
          "forecast_type": "daily"}],
    ]
    for bad in bad_inputs:
        try:
            normalize_entity_specs(bad)
        except CustomLoadError:
            pass
        else:
            raise AssertionError(f"expected CustomLoadError for {bad!r}")


def test_compute_values_weather_forecast():
    day = ForecastDay(
        datetime="2026-12-20T00:00:00+00:00",
        condition="rainy",
        temperature=12.5,
        templow=4.0,
        precipitation=0.8,
    )
    specs = (EntitySpec("weather.home", "weather_forecast", None, "daily"),)
    values = compute_values(specs, {
        "forecast:weather.home:daily": ForecastResult("ok", days=(day,)),
    })
    assert len(values) == 1
    value = values[0]
    assert value.source == "weather_forecast"
    assert value.attribute is None and value.value is None
    assert value.unit is None and value.kind == "ok"
    assert value.forecast == (day,)
    assert value.forecast[0].templow == 4.0
    values = compute_values(specs, {
        "forecast:weather.home:daily": ForecastResult(
            "error", detail="HTTP 500",
        ),
    })
    assert values[0].kind == "error" and values[0].forecast == ()
    assert values[0].detail == "HTTP 500"
    assert compute_values(specs, {}) is None


def test_custom_forecast_widget_fetch_plan_sync_and_render():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.width = width
        self.height = height
        self.seen = None
    def entities(self):
        return [
            {"entity_id": "sensor.x"},
            {"entity_id": "weather.home", "source": "weather_forecast"},
        ]
    def render(self, values, t):
        self.seen = values
        b = bytearray(self.width * self.height * 3)
        b[0] = len(values)
        return bytes(b)
""")
        cfg = custom_display()["widgets"][0]
        widget = make_widget(cfg)
        assert widget.fetch_entities() == ["sensor.x"]
        assert widget.fetch_plan_items() == [
            ("state", "sensor.x"),
            ("forecast", "weather.home", "daily"),
        ]
        days = (
            ForecastDay("2026-12-20", "sunny", 5.0, 1.0, 0.0),
            ForecastDay("2026-12-21", "rainy", 4.0, 0.0, 1.5),
        )
        client = FakeClient(
            values={"sensor.x": ok(9)},
            forecasts={("weather.home", "daily"):
                       ForecastResult("ok", days=days)},
        )
        plan = build_fetch_plan([widget], [cfg], client)
        assert [k for k, _ in plan.requests] == [
            "state:sensor.x", "forecast:weather.home:daily"
        ]
        assert [k for k, _ in plan.targets] == [
            "state:sensor.x", "forecast:weather.home:daily"
        ]
        store = InMemoryStore()
        for key, request in plan.requests:
            store.put(key, request())
        assert client.calls == [
            ("value", "sensor.x"),
            ("forecast", "weather.home", "daily"),
        ]
        assert sync_widgets(store, plan.targets) is True
        frame = widget.render(0.0)
        assert frame[0] == 2
        seen = widget._instance.seen
        assert [v.source for v in seen] == ["state", "weather_forecast"]
        assert seen[1].forecast == days


def test_forecast_fetch_error_uses_core_grace_and_logs_once():
    with temp_project() as root:
        write_widget(root, "widgets/w.py", """\
class W:
    def __init__(self, width, height, params):
        self.width = width
        self.height = height
    def entities(self):
        return [{"entity_id": "weather.home", "source": "weather_forecast"}]
    def render(self, values, t):
        return bytes(self.width * self.height * 3)
""")
        widget = make_widget(stale_after=120.0)
        with captured_logs("led_matrix_ha_display.widgets.custom") as recs:
            widget.update(
                ForecastResult("error", detail="boom"),
                key="forecast:weather.home:daily",
            )
            frame = widget.render(0.0)
        assert frame != bytes(192)
        warnings = [r for r in recs if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "fetch error for forecast:weather.home:daily: boom" in (
            warnings[0].getMessage()
        )


# ---------------------------------------------------------------------------
# HA REST client: weather.get_forecasts parsing and request
# ---------------------------------------------------------------------------


def test_parse_weather_forecast_valid_and_partial_fields():
    from led_matrix_ha_display.ha_client import parse_weather_forecast
    payload = (b'{"service_response": {"weather.home": {"forecast": ['
               b'{"datetime": "2026-12-20", "condition": "rainy", '
               b'"temperature": 12, "templow": 4.5, "precipitation": 0.8, '
               b'"wind_speed": 5}, '
               b'{"condition": null, "temperature": "bad"}, '
               b'{"datetime": "2026-12-22", "condition": "sunny", '
               b'"temperature": true, "precipitation": null}]}}}')
    result = parse_weather_forecast(payload, "weather.home")
    assert result.kind == "ok"
    assert result.days == (
        ForecastDay("2026-12-20", "rainy", 12.0, 4.5, 0.8),
        ForecastDay(None, None, None, None, None),
        ForecastDay("2026-12-22", "sunny", None, None, None),
    )
    assert result.detail == ""


def test_parse_weather_forecast_unusable_and_error_cases():
    from led_matrix_ha_display.ha_client import parse_weather_forecast
    cases = [
        (b'{}', "no weather forecast"),
        (b'{"service_response": {}}', "no weather forecast"),
        (b'{"service_response": {"weather.home": {"forecast": "x"}}}',
         "malformed"),
        (b'{"service_response": {"weather.home": {"forecast": []}}}',
         "empty daily forecast"),
        (b'{"service_response": {"weather.home": {"forecast": [1]}}}',
         "malformed"),
    ]
    for payload, needle in cases:
        result = parse_weather_forecast(payload, "weather.home")
        assert result.kind == "unusable", payload
        assert needle in result.detail, (payload, result.detail)
    for payload in (b"not json", b"[]"):
        try:
            parse_weather_forecast(payload, "weather.home")
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for {payload!r}")


def test_ha_client_get_forecast_request_and_error_classification():
    import urllib.request

    captured = {}

    class Resp:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return self.payload

    payload = (b'{"service_response": {"weather.home": {"forecast": ['
               b'{"datetime": "2026-12-20", "condition": "sunny", '
               b'"temperature": 20, "templow": 10, "precipitation": 0}]}}}')

    def fake_urlopen(req, timeout=10):
        captured["url"] = req.full_url
        captured["method"] = req.get_method()
        captured["body"] = req.data
        captured["headers"] = dict(req.header_items())
        return Resp(payload)

    previous = urllib.request.urlopen
    urllib.request.urlopen = fake_urlopen
    try:
        client = HomeAssistantClient("http://ha.local:8123", "tok")
        result = client.get_forecast("weather.home", "daily")
    finally:
        urllib.request.urlopen = previous
    assert result.kind == "ok" and result.days[0].templow == 10.0
    assert captured["url"] == (
        "http://ha.local:8123/api/services/weather/get_forecasts"
        "?return_response=true"
    )
    assert captured["method"] == "POST"
    assert captured["body"] == b'{"entity_id": "weather.home", "type": "daily"}'
    assert "Authorization" in captured["headers"]

    previous = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=10: Resp(b"bad json")
    try:
        client = HomeAssistantClient("http://ha.local:8123", "tok")
        bad = client.get_forecast("weather.home")
    finally:
        urllib.request.urlopen = previous
    assert bad.kind == "error" and "invalid JSON" in bad.detail
