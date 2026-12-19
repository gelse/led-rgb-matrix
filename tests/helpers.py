"""Shared fixtures for the fetch/render decoupling suites.

Plain classes and a context manager — no pytest, matching the existing
suites: FakeClient (canned HA results + call log), FakeClock and
FakeEvent (injected time/stop for thread-free cadence tests), and
captured_logs() for asserting on log output.
"""

from __future__ import annotations

import logging
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display.ha_client import (  # noqa: E402
    EntityResult,
    ForecastResult,
    HistoryResult,
)
from led_matrix_ha_display.text import configure_font  # noqa: E402


PROJECT = Path(__file__).resolve().parent.parent


def configure_font_for_tests() -> None:
    """Configure the BDF font from the driver submodule relative path."""
    configure_font()


# Configure on import so widget-building tests work when run standalone.
configure_font_for_tests()


class FakeClient:
    """Canned Home Assistant client: no network, every call logged.

    values:     {entity_id: EntityResult} — unknown entities fall back to
                an ok result (value 0.0) so a whole plan can run.
    histories:  {tuple(entity_ids): HistoryResult} — unknown entity tuples
                fall back to an empty ok result.
    forecasts:  {(entity_id, forecast_type): ForecastResult} — unknown
                keys fall back to an empty ok forecast.
    calls:      ("value", entity_id), ("forecast", entity_id, type) and
                ("history", entity_ids, seconds) in call order.
    """

    def __init__(self, values: dict | None = None,
                 histories: dict | None = None,
                 forecasts: dict | None = None) -> None:
        self.values = dict(values or {})
        self.histories = dict(histories or {})
        self.forecasts = dict(forecasts or {})
        self.calls: list[tuple] = []

    def get_value(self, entity_id: str) -> EntityResult:
        self.calls.append(("value", entity_id))
        return self.values.get(
            entity_id, EntityResult("ok", value=0.0, unit=None, detail="")
        )

    def get_history(self, entity_ids: list[str],
                    seconds_back: float) -> HistoryResult:
        self.calls.append(("history", tuple(entity_ids), seconds_back))
        return self.histories.get(
            tuple(entity_ids), HistoryResult("ok")
        )

    def get_forecast(self, entity_id: str,
                     forecast_type: str = "daily") -> ForecastResult:
        self.calls.append(("forecast", entity_id, forecast_type))
        return self.forecasts.get(
            (entity_id, forecast_type), ForecastResult("ok")
        )


class FakeClock:
    """Monotonic-clock stand-in: starts at `start`, moves only on advance()."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeEvent:
    """threading.Event stand-in whose wait() never blocks.

    wait() records every timeout; with stop_after_waits set it reads as
    set from that wait() call on, which terminates a cadence loop after a
    scripted number of batches.
    """

    def __init__(self, stop_after_waits: int | None = None) -> None:
        self._set = False
        self.waits: list[float] = []
        self._stop_after = stop_after_waits

    def is_set(self) -> bool:
        return self._set

    def set(self) -> None:
        self._set = True

    def wait(self, timeout: float | None = None) -> bool:
        self.waits.append(timeout)
        if (self._stop_after is not None
                and len(self.waits) >= self._stop_after):
            self._set = True
        return self._set


@contextmanager
def captured_logs(logger_name: str):
    """Collect every record the named logger emits inside the block."""
    logger = logging.getLogger(logger_name)
    records: list[logging.LogRecord] = []

    class _Handler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Handler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
