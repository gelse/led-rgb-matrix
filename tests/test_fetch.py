"""Tests for the fetcher: plan building, batch execution, cadence loop."""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.fetcher import FetchPlan, Fetcher, build_fetch_plan  # noqa: E402
from led_matrix_ha_display.ha_client import EntityResult, HistoryResult  # noqa: E402
from led_matrix_ha_display.segments import Segment  # noqa: E402
from led_matrix_ha_display.store import InMemoryStore  # noqa: E402
from led_matrix_ha_display.widgets import create_widget  # noqa: E402

from helpers import FakeClient, FakeClock, FakeEvent, captured_logs  # noqa: E402

SEG = Segment("battery", 0, 0, 63, 63)


def bar_cfg(entity: str, **overrides) -> dict:
    cfg = {"type": "simplebar", "segment": "battery", "entity": entity,
           "min": 0, "max": 100}
    cfg.update(overrides)
    return cfg


def entity(entity_id: str = "sensor.h", **overrides) -> dict:
    entry = {"entity_id": entity_id, "name": "H", "colour": [0, 255, 0],
             "min": 0, "max": 100, "display_legend": False}
    entry.update(overrides)
    return entry


def stats_cfg(**overrides) -> dict:
    cfg = {"type": "statistics", "segment": "battery",
           "entities": [entity()]}
    cfg.update(overrides)
    return cfg


def slideshow_cfg(content: list[dict]) -> dict:
    return {"type": "slideshow", "segment": "battery", "content": content}


def built(cfgs: list[dict]) -> tuple[list, list[dict]]:
    """(widgets, cfgs) for the plan — one widget per cfg, same segment."""
    return [create_widget(cfg, SEG) for cfg in cfgs], cfgs


def keys(plan: FetchPlan) -> list[str]:
    return [key for key, _ in plan.requests]


# ---------------------------------------------------------------------------
# Plan building: keys, dedup, paths, ordering, state/history split
# ---------------------------------------------------------------------------


def test_state_keys_unique_in_first_seen_order():
    client = FakeClient()
    widgets, cfgs = built([bar_cfg("sensor.b"), bar_cfg("sensor.a"),
                           bar_cfg("sensor.b")])
    plan = build_fetch_plan(widgets, cfgs, client)
    assert keys(plan) == ["state:sensor.b", "state:sensor.a"]


def test_state_requests_come_before_history_requests():
    client = FakeClient()
    widgets, cfgs = built([stats_cfg(), bar_cfg("sensor.x")])
    plan = build_fetch_plan(widgets, cfgs, client)
    assert keys(plan) == ["state:sensor.x", "history:widgets[0]"]


def test_history_key_uses_widget_index_and_content_path():
    client = FakeClient()
    cfgs = [slideshow_cfg([stats_cfg(), bar_cfg("sensor.a")])]
    widget = create_widget(cfgs[0], SEG)
    plan = build_fetch_plan([widget], cfgs, client)
    assert keys(plan) == [
        "state:sensor.a",           # state first, first-seen in leaf order
        "history:widgets[0]/content[0]",  # slideshow child: validation path
    ]


def test_state_request_calls_get_value():
    client = FakeClient(values={"sensor.a": EntityResult("ok", value=7.0)})
    widgets, cfgs = built([bar_cfg("sensor.a")])
    plan = build_fetch_plan(widgets, cfgs, client)
    [(key, request)] = plan.requests
    assert key == "state:sensor.a"
    assert request().value == 7.0
    assert client.calls == [("value", "sensor.a")]


def test_history_request_calls_get_history_with_window():
    canned = HistoryResult("ok", {"sensor.h": [(1.0, 5.0)]})
    client = FakeClient(histories={("sensor.h",): canned})
    widgets, cfgs = built([stats_cfg()])
    plan = build_fetch_plan(widgets, cfgs, client)
    [(key, request)] = plan.requests
    assert key == "history:widgets[0]"
    assert request() is canned
    assert client.calls == [
        ("history", ("sensor.h",), widgets[0].window_seconds)
    ]


def test_targets_cover_every_leaf_with_fanned_state_keys():
    client = FakeClient()
    cfgs = [bar_cfg("sensor.a"),
            slideshow_cfg([bar_cfg("sensor.a"), stats_cfg()])]
    widgets, cfgs = built(cfgs)
    plan = build_fetch_plan(widgets, cfgs, client)
    state_targets = [t for t in plan.targets if t[0].startswith("state:")]
    history_targets = [t for t in plan.targets if t[0].startswith("history:")]
    # two state leaves share one deduped key; the statistics leaf has its own
    assert [key for key, _ in state_targets] == [
        "state:sensor.a", "state:sensor.a"]
    assert [key for key, _ in history_targets] == [
        "history:widgets[1]/content[1]"]
    # every target is a real leaf widget
    assert all(widget.NEEDS_HISTORY is False for _, widget in state_targets)
    assert history_targets[0][1].NEEDS_HISTORY is True


# ---------------------------------------------------------------------------
# Batch execution: progressive puts into the store
# ---------------------------------------------------------------------------


def test_run_batch_puts_every_result():
    client = FakeClient(values={
        "sensor.a": EntityResult("ok", value=1.0),
        "sensor.b": EntityResult("unusable", detail="gone"),
    })
    widgets, cfgs = built([bar_cfg("sensor.a"), bar_cfg("sensor.b")])
    plan = build_fetch_plan(widgets, cfgs, client)
    store = InMemoryStore()
    Fetcher(plan, store, 10.0).run_batch()
    assert store.revision() == 2
    assert store.get("state:sensor.a").result.value == 1.0
    assert store.get("state:sensor.b").result.kind == "unusable"


def test_run_batch_puts_progressively():
    """Each result lands before the next request starts (prefetch)."""
    store = InMemoryStore()
    first_done_before_second = []

    def first():
        return EntityResult("ok", value=1.0)

    def second():
        first_done_before_second.append(store.get("state:first") is not None)
        return EntityResult("ok", value=2.0)

    plan = FetchPlan(requests=[("state:first", first),
                               ("state:second", second)], targets=[])
    Fetcher(plan, store, 10.0).run_batch()
    assert first_done_before_second == [True]
    assert store.get("state:second").result.value == 2.0
    assert store.revision() == 2


def test_run_batch_stores_error_results_too():
    """Every outcome replaces the entry — errors are cached like the rest."""
    client = FakeClient(values={
        "sensor.a": EntityResult("error", detail="could not reach HA"),
    })
    widgets, cfgs = built([bar_cfg("sensor.a")])
    plan = build_fetch_plan(widgets, cfgs, client)
    store = InMemoryStore()
    Fetcher(plan, store, 10.0).run_batch()
    entry = store.get("state:sensor.a")
    assert entry.result.kind == "error"
    assert entry.version == 1


# ---------------------------------------------------------------------------
# Cadence loop: start-to-start interval, overrun warning, stop awareness
# ---------------------------------------------------------------------------


def plan_with(request) -> FetchPlan:
    return FetchPlan(requests=[("state:a", request)], targets=[])


def test_run_waits_start_to_start_on_interval():
    client = FakeClient()
    store = InMemoryStore()
    clock = FakeClock()
    event = FakeEvent(stop_after_waits=1)
    Fetcher(plan_with(lambda: client.get_value("sensor.a")),
            store, 10.0, event, clock).run()
    assert len(client.calls) == 1          # exactly one batch
    assert event.waits == [10.0]           # full interval, batch was instant


def test_run_repeats_batches_until_stop():
    client = FakeClient()
    store = InMemoryStore()
    event = FakeEvent(stop_after_waits=2)
    Fetcher(plan_with(lambda: client.get_value("sensor.a")),
            store, 10.0, event, FakeClock()).run()
    assert len(client.calls) == 2
    assert event.waits == [10.0, 10.0]


def test_run_overrun_logs_warning_and_waits_zero():
    clock = FakeClock()

    def slow_request():
        clock.advance(12.0)                # batch overruns the 10 s interval
        return EntityResult("ok", value=1.0)

    store = InMemoryStore()
    event = FakeEvent(stop_after_waits=1)
    with captured_logs("led_matrix_ha_display.fetcher") as records:
        Fetcher(plan_with(slow_request), store, 10.0, event, clock).run()
    warnings = [r for r in records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1, [r.getMessage() for r in records]
    message = warnings[0].getMessage()
    assert "12.0s" in message and "10.0s" in message
    assert "falling behind" in message
    assert event.waits == [0.0]            # behind schedule → no idle wait


def test_run_stops_before_any_batch_when_event_already_set():
    client = FakeClient()
    store = InMemoryStore()
    event = FakeEvent()
    event.set()
    Fetcher(plan_with(lambda: client.get_value("sensor.a")),
            store, 10.0, event, FakeClock()).run()
    assert client.calls == []
    assert store.revision() == 0
    assert event.waits == []


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
