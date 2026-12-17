"""Tests for sync_widgets: wake, equality gating, leaf routing, integration."""

import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.compositor import Compositor  # noqa: E402
from led_matrix_ha_display.ha_client import EntityResult, HistoryResult  # noqa: E402
from led_matrix_ha_display.segments import Segment  # noqa: E402
from led_matrix_ha_display.store import InMemoryStore  # noqa: E402
from led_matrix_ha_display.sync import sync_widgets  # noqa: E402
from led_matrix_ha_display.widgets import create_widget  # noqa: E402
from led_matrix_ha_display.widgets.alert import Alert  # noqa: E402
from led_matrix_ha_display.widgets.simplebar import Simplebar  # noqa: E402
from led_matrix_ha_display.widgets.statistics import Statistics  # noqa: E402

from helpers import captured_logs  # noqa: E402

SEG = Segment("battery", 0, 0, 63, 63)


def bar_cfg(entity: str = "sensor.a", **overrides) -> dict:
    cfg = {"type": "simplebar", "segment": "battery", "entity": entity,
           "min": 0, "max": 100}
    cfg.update(overrides)
    return cfg


def alert_cfg(**overrides) -> dict:
    cfg = {"type": "alert", "segment": "battery", "display_duration": 2,
           "alerts": [{"entity": "sensor.a", "condition": "0 <= x <= 45",
                       "symbol": "battery_low.ppm",
                       "text": "Battery low!"}]}
    cfg.update(overrides)
    return cfg


def stats_cfg(entity_id: str = "sensor.h", **overrides) -> dict:
    cfg = {"type": "statistics", "segment": "battery",
           "entities": [{"entity_id": entity_id, "name": "H",
                         "colour": [0, 255, 0], "min": 0, "max": 100,
                         "display_legend": False}]}
    cfg.update(overrides)
    return cfg


def history_result(entity_id: str = "sensor.h",
                   now: float | None = None) -> HistoryResult:
    now = time.time() if now is None else now
    return HistoryResult("ok", {entity_id: [(now - 60.0, 50.0)]})


class CountingBar(Simplebar):
    """Simplebar that counts update() calls (gating/routing proof)."""

    def __init__(self, cfg: dict, segment: Segment) -> None:
        super().__init__(cfg, segment)
        self.update_calls = 0

    def update(self, result, key=None) -> None:
        self.update_calls += 1
        super().update(result, key=key)


class CountingAlert(Alert):
    """Alert that counts update() calls (equality-gate proof)."""

    def __init__(self, cfg: dict, segment: Segment) -> None:
        super().__init__(cfg, segment)
        self.update_calls = 0

    def update(self, result, key=None) -> None:
        self.update_calls += 1
        super().update(result, key=key)


class CountingStats(Statistics):
    """Statistics that counts both receive methods (routing proof)."""

    def __init__(self, cfg: dict, segment: Segment) -> None:
        super().__init__(cfg, segment)
        self.update_calls = 0
        self.update_history_calls = 0

    def update(self, result, key=None) -> None:
        self.update_calls += 1
        super().update(result, key=key)

    def update_history(self, result) -> None:
        self.update_history_calls += 1
        super().update_history(result)


# ---------------------------------------------------------------------------
# Revision wake
# ---------------------------------------------------------------------------


def test_empty_store_returns_false_and_leaves_widget_alone():
    store = InMemoryStore()
    widget = CountingBar(bar_cfg(), SEG)
    assert sync_widgets(store, [("state:sensor.a", widget)]) is False
    assert widget.update_calls == 0
    assert widget.result is None


def test_missing_target_key_is_skipped():
    store = InMemoryStore()
    store.put("state:other", EntityResult("ok", value=1.0))
    widget = CountingBar(bar_cfg(), SEG)
    assert sync_widgets(store, [("state:sensor.a", widget)]) is False
    assert widget.update_calls == 0


# ---------------------------------------------------------------------------
# Equality gating
# ---------------------------------------------------------------------------


def test_first_sync_applies_none_to_result():
    store = InMemoryStore()
    widget = CountingBar(bar_cfg(), SEG)
    store.put("state:sensor.a", EntityResult("ok", value=55.0, unit="%"))
    assert sync_widgets(store, [("state:sensor.a", widget)]) is True
    assert widget.update_calls == 1
    assert widget.result.value == 55.0


def test_identical_result_is_not_applied_again():
    store = InMemoryStore()
    widget = CountingBar(bar_cfg(), SEG)
    targets = [("state:sensor.a", widget)]
    result = EntityResult("ok", value=55.0, unit="%")
    store.put("state:sensor.a", result)
    assert sync_widgets(store, targets) is True
    # same value from a later fetch: revision moved, equality gate blocks
    store.put("state:sensor.a", EntityResult("ok", value=55.0, unit="%"))
    assert sync_widgets(store, targets) is False
    assert widget.update_calls == 1


def test_changed_result_updates_once():
    store = InMemoryStore()
    widget = CountingBar(bar_cfg(), SEG)
    targets = [("state:sensor.a", widget)]
    store.put("state:sensor.a", EntityResult("ok", value=10.0))
    assert sync_widgets(store, targets) is True
    assert sync_widgets(store, targets) is False      # unchanged → no call
    store.put("state:sensor.a", EntityResult("ok", value=20.0))
    assert sync_widgets(store, targets) is True
    assert widget.update_calls == 2


def test_identical_alert_result_is_not_applied_again():
    store = InMemoryStore()
    widget = CountingAlert(alert_cfg(), SEG)
    targets = [("state:sensor.a", widget)]
    store.put("state:sensor.a", EntityResult("ok", value=30, unit="%"))
    assert sync_widgets(store, targets) is True
    assert widget.update_calls == 1
    assert widget.result_for("state:sensor.a").value == 30
    # identical alert values from a later fetch must not repaint forever
    store.put("state:sensor.a", EntityResult("ok", value=30, unit="%"))
    assert sync_widgets(store, targets) is False
    assert widget.update_calls == 1


def test_changed_alert_result_updates_once():
    store = InMemoryStore()
    widget = CountingAlert(alert_cfg(), SEG)
    targets = [("state:sensor.a", widget)]
    store.put("state:sensor.a", EntityResult("ok", value=30, unit="%"))
    assert sync_widgets(store, targets) is True
    assert sync_widgets(store, targets) is False
    store.put("state:sensor.a", EntityResult("ok", value=50, unit="%"))
    assert sync_widgets(store, targets) is True
    assert widget.update_calls == 2
    assert widget.result_for("state:sensor.a").value == 50


def test_alert_equality_gate_is_per_entity():
    cfg = alert_cfg(alerts=[
        {"entity": "sensor.a", "condition": "0 <= x <= 45",
         "symbol": "battery_low.ppm", "text": "A"},
        {"entity": "sensor.b", "condition": "0 <= x <= 45",
         "symbol": "battery_low.ppm", "text": "B"},
    ])
    store = InMemoryStore()
    widget = CountingAlert(cfg, SEG)
    targets = [("state:sensor.a", widget),
               ("state:sensor.b", widget)]
    store.put("state:sensor.a", EntityResult("ok", value=30))
    store.put("state:sensor.b", EntityResult("ok", value=30))
    assert sync_widgets(store, targets) is True
    assert widget.update_calls == 2
    assert sync_widgets(store, targets) is False
    store.put("state:sensor.a", EntityResult("ok", value=31))
    assert sync_widgets(store, targets) is True
    assert widget.update_calls == 3


def test_state_result_fans_out_to_every_target_sharing_the_key():
    store = InMemoryStore()
    first = CountingBar(bar_cfg("sensor.a"), SEG)
    second = CountingBar(bar_cfg("sensor.a"), SEG)
    store.put("state:sensor.a", EntityResult("ok", value=42.0))
    changed = sync_widgets(store, [("state:sensor.a", first),
                                   ("state:sensor.a", second)])
    assert changed is True
    assert first.update_calls == 1
    assert second.update_calls == 1
    assert second.result.value == 42.0


# ---------------------------------------------------------------------------
# Leaf routing
# ---------------------------------------------------------------------------


def test_history_leaf_routes_to_update_history():
    store = InMemoryStore()
    widget = CountingStats(stats_cfg(), SEG)
    store.put("history:widgets[0]", history_result())
    assert sync_widgets(store, [("history:widgets[0]", widget)]) is True
    assert widget.update_history_calls == 1
    assert widget.update_calls == 0          # never the state path


def test_history_leaf_uses_the_equality_gate_too():
    store = InMemoryStore()
    widget = CountingStats(stats_cfg(), SEG)
    targets = [("history:widgets[0]", widget)]
    now = time.time()
    store.put("history:widgets[0]", history_result(now=now))
    assert sync_widgets(store, targets) is True
    # an equal result from a later fetch must not re-bucket the chart
    store.put("history:widgets[0]", history_result(now=now))
    assert sync_widgets(store, targets) is False
    assert widget.update_history_calls == 1
    # sync keeps the gate baseline on widget.result (update_history doesn't)
    assert widget.result is not None


def test_state_leaf_never_takes_the_history_path():
    store = InMemoryStore()
    widget = CountingBar(bar_cfg(), SEG)
    store.put("state:sensor.a", EntityResult("error", detail="boom"))
    assert sync_widgets(store, [("state:sensor.a", widget)]) is True
    assert widget.update_calls == 1
    # a state leaf has no history receive method at all — routing by
    # NEEDS_HISTORY can never send it down the update_history path
    assert not hasattr(widget, "update_history")


# ---------------------------------------------------------------------------
# Log-once semantics survive the sync path
# ---------------------------------------------------------------------------


def test_outage_logs_once_through_sync():
    store = InMemoryStore()
    widget = CountingBar(bar_cfg(), SEG)
    targets = [("state:sensor.a", widget)]
    with captured_logs("led_matrix_ha_display.widgets.base") as records:
        store.put("state:sensor.a",
                  EntityResult("error", detail="could not reach HA"))
        assert sync_widgets(store, targets) is True
        store.put("state:sensor.a",
                  EntityResult("error", detail="could not reach HA"))
        assert sync_widgets(store, targets) is False   # gate: no second call
        # a different error detail is applied but is still a steady outage
        store.put("state:sensor.a",
                  EntityResult("error", detail="HTTP 500"))
        assert sync_widgets(store, targets) is True
        warnings = [r for r in records if r.levelno >= logging.WARNING]
        assert len(warnings) == 1, [r.getMessage() for r in records]

        store.put("state:sensor.a", EntityResult("ok", value=1.0))
        assert sync_widgets(store, targets) is True
        infos = [r for r in records if r.levelno == logging.INFO]
        assert any("available again" in r.getMessage() for r in infos), \
            [r.getMessage() for r in records]


# ---------------------------------------------------------------------------
# Light integration: store → sync → compositor equals a direct update
# ---------------------------------------------------------------------------


def test_synced_state_widget_renders_like_a_directly_updated_one():
    cfg = bar_cfg()
    synced = create_widget(cfg, SEG)
    direct = create_widget(cfg, SEG)
    result = EntityResult("ok", value=75.0, unit="%")
    store = InMemoryStore()
    store.put("state:sensor.a", result)
    assert sync_widgets(store, [("state:sensor.a", synced)]) is True
    direct.update(result)
    compositor = Compositor(segments=[SEG])
    assert (compositor.compose([synced], 0.0)
            == compositor.compose([direct], 0.0))


def test_synced_history_widget_renders_like_a_directly_updated_one():
    cfg = stats_cfg()
    synced = create_widget(cfg, SEG)
    direct = create_widget(cfg, SEG)
    result = history_result()
    store = InMemoryStore()
    store.put("history:widgets[0]", result)
    assert sync_widgets(store, [("history:widgets[0]", synced)]) is True
    direct.update_history(result)
    compositor = Compositor(segments=[SEG])
    assert (compositor.compose([synced], 0.0)
            == compositor.compose([direct], 0.0))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
