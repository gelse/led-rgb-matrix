"""Tests for the slideshow widget: slots, children, container plumbing."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.compositor import Compositor
from led_matrix_ha_display.ha_client import EntityResult
from led_matrix_ha_display.segments import Segment
from led_matrix_ha_display.widgets import build_widgets, create_widget, iter_leaves

SEG = Segment("battery", 0, 0, 63, 31)


def child_cfg(entity: str, **overrides) -> dict:
    cfg = {"type": "simplebar", "segment": "battery", "entity": entity,
           "min": 0, "max": 100}
    cfg.update(overrides)
    return cfg


def slideshow_cfg(**overrides) -> dict:
    cfg = {"type": "slideshow", "segment": "battery",
           "content": [child_cfg("sensor.a"), child_cfg("sensor.b"),
                       child_cfg("sensor.c")]}
    cfg.update(overrides)
    return cfg


def ok(value) -> EntityResult:
    return EntityResult("ok", value=value, unit="%")


def updated_slideshow(**overrides):
    """Slideshow whose children hold clearly different values (10/50/90)."""
    widget = create_widget(slideshow_cfg(**overrides), SEG)
    for child, value in zip(widget.children, (10, 50, 90)):
        child.update(ok(value))
    return widget


def test_wants_animation_always():
    assert create_widget(slideshow_cfg(), SEG).wants_animation() is True


def test_default_duration_is_10():
    assert create_widget(slideshow_cfg(), SEG).duration == 10


def test_explicit_duration():
    assert create_widget(slideshow_cfg(duration=2), SEG).duration == 2


def test_children_built_against_same_segment():
    widget = create_widget(slideshow_cfg(), SEG)
    assert len(widget.children) == 3
    assert all(child.segment is widget.segment for child in widget.children)


def test_first_slide_at_t0():
    widget = updated_slideshow()
    assert widget.render(0.0) == widget.children[0].render(0.0)


def test_slot_advances_at_duration_boundaries():
    widget = updated_slideshow()
    frames = [widget.render(t) for t in (0.0, 10.0, 20.0, 30.0)]
    assert frames[0] == widget.children[0].render(0.0)
    assert frames[1] == widget.children[1].render(10.0)
    assert frames[2] == widget.children[2].render(20.0)
    # wraps back to the first child after the last
    assert frames[3] == frames[0]
    # distinct values → distinct bar heights → distinct frames
    assert len({bytes(f) for f in frames}) == 3


def test_slot_fractional_time_stays_on_slide():
    widget = updated_slideshow()
    assert widget.render(9.99) == widget.children[0].render(9.99)


def test_custom_duration_changes_slot_math():
    widget = updated_slideshow(duration=2)
    assert widget.render(1.9) == widget.children[0].render(1.9)
    assert widget.render(2.0) == widget.children[1].render(2.0)
    assert widget.render(4.0) == widget.children[2].render(4.0)
    assert widget.render(6.0) == widget.children[0].render(6.0)  # wraps


def test_iter_leaves_descends_into_children():
    widget = create_widget(slideshow_cfg(), SEG)
    pairs = list(iter_leaves(widget, slideshow_cfg()))
    assert [cfg["entity"] for _, cfg in pairs] == [
        "sensor.a", "sensor.b", "sensor.c"]
    assert [w for w, _ in pairs] == widget.children


def test_iter_leaves_plain_widget_is_single_pair():
    cfg = child_cfg("sensor.x")
    widget = create_widget(cfg, SEG)
    assert list(iter_leaves(widget, cfg)) == [(widget, cfg)]


def test_build_widgets_children_use_content_rect():
    seg = Segment("battery", 0, 0, 63, 31, outline_size=2)
    [widget] = build_widgets([slideshow_cfg()], [seg])
    assert widget.segment == seg.content_rect()
    assert all(child.segment is widget.segment
               for child in widget.children)


def test_compose_differs_between_slots():
    widget = updated_slideshow()
    f0 = Compositor().compose([widget], 0.0)
    f10 = Compositor().compose([widget], 10.0)
    assert len(f0) == 64 * 64 * 3
    assert f0 != f10


def test_hidden_slide_stays_fresh():
    """A child updated while hidden renders its new value when shown."""
    widget = updated_slideshow()
    widget.children[1].update(ok(5))  # hidden at t=0
    assert widget.render(10.0) == widget.children[1].render(10.0)
    assert widget.render(10.0) != updated_slideshow().render(10.0)
