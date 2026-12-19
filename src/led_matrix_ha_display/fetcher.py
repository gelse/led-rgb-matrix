"""Background fetching: the plan built at startup and the fetcher thread.

All Home Assistant I/O lives on this side of the decoupling. The plan is
built once from validated config + built widgets; the fetcher thread then
runs it in serial batches at a fixed start-to-start cadence, putting each
result into the store immediately after its request (progressive
prefetch). It touches nothing but the store — widgets, compositor and
ledcat stay owned by the main thread.

Keys use the validation-path vocabulary (readable in logs):
- `state:<entity_id>` — one request per unique entity, first-seen order;
  the result fans out to every leaf sharing the key at sync time.
- `history:widgets[N]` / `history:widgets[N]/content[i]` — one history
  request per statistics leaf, window from the leaf's `window_seconds`
  (the config's `period_to_show`).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .widgets import iter_leaves

log = logging.getLogger(__name__)

# A plan request: zero-argument callable returning an opaque fetch result.
Request = Callable[[], object]


@dataclass(frozen=True)
class FetchPlan:
    """Startup-derived wiring: what to fetch, and where each result lands.

    requests: (key, request_callable) batch targets — state entities
              first (unique, first-seen order), then weather forecasts,
              then history leaves.
    targets:  (key, leaf_widget) sync targets — one per leaf, so state
              results fan out and each history result lands on its own
              widget.
    """

    requests: list[tuple[str, Request]]
    targets: list[tuple[str, object]]


def _process_leaf(leaf: object, leaf_cfg: dict, key: str,
                  state_requests: list, forecast_requests: list,
                  history_requests: list, targets: list, seen: set,
                  client) -> None:
    """Register one fetch leaf: state/forecast/history requests."""
    if leaf.NEEDS_HISTORY:
        entity_ids = [e["entity_id"] for e in leaf_cfg["entities"]]
        window = leaf.window_seconds
        history_requests.append(
            (key, lambda ids=entity_ids, w=window:
             client.get_history(ids, w))
        )
        targets.append((key, leaf))
    elif "entity" in leaf_cfg:
        entity_id = leaf_cfg["entity"]
        state_key = f"state:{entity_id}"
        targets.append((state_key, leaf))
        if entity_id not in seen:
            seen.add(entity_id)
            state_requests.append(
                (state_key, lambda eid=entity_id: client.get_value(eid))
            )
    elif hasattr(leaf, "fetch_plan_items"):
        # Custom widgets mix state entities (incl. attribute sources) and
        # declarative weather-forecast requests in declaration order.
        for item in leaf.fetch_plan_items():
            if item[0] == "state":
                entity_id = item[1]
                state_key = f"state:{entity_id}"
                targets.append((state_key, leaf))
                if entity_id not in seen:
                    seen.add(entity_id)
                    state_requests.append(
                        (state_key,
                         lambda eid=entity_id: client.get_value(eid))
                    )
            elif item[0] == "forecast":
                entity_id, forecast_type = item[1], item[2]
                forecast_key = f"forecast:{entity_id}:{forecast_type}"
                targets.append((forecast_key, leaf))
                marker = ("forecast", entity_id, forecast_type)
                if marker not in seen:
                    seen.add(marker)
                    forecast_requests.append(
                        (forecast_key,
                         lambda eid=entity_id, ft=forecast_type:
                         client.get_forecast(eid, ft))
                    )
    else:
        # Multi-entity widgets (e.g. Alert) register every entity.
        for entity_id in leaf.fetch_entities():
            key_e = f"state:{entity_id}"
            targets.append((key_e, leaf))
            if entity_id not in seen:
                seen.add(entity_id)
                state_requests.append(
                    (key_e, lambda eid=entity_id: client.get_value(eid))
                )


def build_fetch_plan(widgets: list, widget_cfgs: list[dict],
                     client) -> FetchPlan:
    """Build batch requests and sync targets from built widgets + config.

    Walks every leaf (containers fan out to hidden slides too) exactly
    once, so the plan and the sync wiring can never drift apart.
    Also walks into any alert widget's ``no_alert_widget`` so its leaves
    (state and history) are fetched and synced directly.
    """
    state_requests: list[tuple[str, Request]] = []
    forecast_requests: list[tuple[str, Request]] = []
    history_requests: list[tuple[str, Request]] = []
    targets: list[tuple[str, object]] = []
    seen: set = set()

    for index, (widget, cfg) in enumerate(zip(widgets, widget_cfgs)):
        for leaf, leaf_cfg, rel_path in iter_leaves(widget, cfg, paths=True):
            key = f"history:widgets[{index}]"
            if rel_path:
                key += f"/{rel_path}"
            _process_leaf(leaf, leaf_cfg, key, state_requests,
                          forecast_requests, history_requests, targets,
                          seen, client)

        # Also discover leaves inside an alert's no_alert_widget so its
        # entities (state + history) are fetched and synced directly.
        if (hasattr(widget, "_no_alert_widget")
                and widget._no_alert_widget is not None):
            nested_cfg = cfg.get("no_alert_widget")
            if isinstance(nested_cfg, dict):
                for leaf, leaf_cfg, rel_path in iter_leaves(
                        widget._no_alert_widget, nested_cfg, paths=True):
                    key = f"history:widgets[{index}]/no_alert_widget"
                    if rel_path:
                        key += f"/{rel_path}"
                    _process_leaf(leaf, leaf_cfg, key, state_requests,
                                  forecast_requests, history_requests,
                                  targets, seen, client)

    return FetchPlan(
        requests=state_requests + forecast_requests + history_requests,
        targets=targets,
    )


class Fetcher:
    """Executes a FetchPlan in batches on a fixed start-to-start cadence.

    Thread contract: run() runs in the fetcher thread only and writes to
    the store (one put per request); the render loop reads the store
    concurrently — the store's lock is the only synchronisation.
    """

    def __init__(self, plan: FetchPlan, store, interval: float,
                 stop_event: threading.Event | None = None,
                 clock=None) -> None:
        self.plan = plan
        self.store = store
        self.interval = interval
        self.stop_event = (stop_event if stop_event is not None
                           else threading.Event())
        self._clock = clock if clock is not None else time.monotonic

    def set_plan(self, plan: FetchPlan) -> None:
        """Replace the fetch plan used from the next batch on.

        Called from the render loop after a custom widget reload; the
        fetcher thread reads ``self.plan`` once per batch, so swapping the
        attribute between batches is safe.
        """
        self.plan = plan

    def run_batch(self) -> None:
        """Fetch every plan request once, putting each result immediately.

        Results land progressively: a slow request later in the batch
        does not hold back the ones already finished.
        """
        for key, request in self.plan.requests:
            self.store.put(key, request())

    def run(self) -> None:
        """Cadence loop until stop_event: batch → overrun warning → wait.

        Start-to-start on `interval`: the wait is whatever is left of the
        interval after the batch, so a slow batch is followed by a short
        (or zero) wait rather than a drifting schedule. Every wait is
        stop-aware via Event.wait(timeout).
        """
        while not self.stop_event.is_set():
            start = self._clock()
            self.run_batch()
            elapsed = self._clock() - start
            if elapsed > self.interval:
                log.warning(
                    "fetch batch took %.1fs — longer than update_interval "
                    "%.1fs; fetches are falling behind",
                    elapsed, self.interval,
                )
            wait = max(self.interval - elapsed, 0.0)
            if self.stop_event.wait(timeout=wait):
                break
