"""Home Assistant REST API client.

Fetches entity state from a Home Assistant instance via the REST API and
classifies the outcome as:

- ok       — a numeric value (plus unit) is available
- unusable — HA answered but has no usable value (404, unavailable,
             unknown, non-numeric state) -> the widget shows the ? sprite
- error    — the fetch failed (unreachable, timeout, 5xx, auth) -> the
             widget shows the ! sprite

History fetches (statistics widget) are classified the same way:
- ok       — the request answered; the payload is parsed into per-entity
             series (entities with no data in the window are simply
             absent from the series dict)
- error    — the request failed (unreachable, timeout, 5xx, bad request)
             -> the widget shows the ! sprite

The client talks only to Home Assistant's REST API, using the long-lived
access token supplied by the operator in config/global.json.
"""

from __future__ import annotations

import datetime
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field


def _epoch(iso_ts: str) -> float | None:
    """Parse an ISO-8601 timestamp to epoch seconds; None on garbage."""
    try:
        return datetime.datetime.fromisoformat(iso_ts).timestamp()
    except (ValueError, TypeError):
        return None


def _numeric(state: object) -> float | None:
    """Parse a history state to a number; None for unknown/unavailable/…"""
    try:
        return float(state)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def parse_history(payload: bytes) -> dict[str, list[tuple[float, float | None]]]:
    """Parse the REST history payload into {entity_id: [(epoch, value)]}.

    One entry per state change, ascending by time; non-numeric states
    (unknown/unavailable) become None values — a hole the statistics
    widget renders as a gap rather than a invented value.
    """
    try:
        data = json.loads(payload.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("invalid JSON from Home Assistant history endpoint")
    if not isinstance(data, list):
        raise ValueError("unexpected history payload: expected a list")
    for one in data:
        if not isinstance(one, list):
            raise ValueError(
                "unexpected history payload: expected lists of states"
            )

    series: dict[str, list[tuple[float, float | None]]] = {}
    for one in data:
        if not one:
            continue
        first = one[0] if isinstance(one[0], dict) else {}
        entity_id = first.get("entity_id")
        if not isinstance(entity_id, str):
            continue
        points: list[tuple[float, float | None]] = []
        for state in one:
            if not isinstance(state, dict):
                continue
            ts = _epoch(state.get("last_changed", ""))
            if ts is None:
                continue
            points.append((ts, _numeric(state.get("state"))))
        points.sort(key=lambda p: p[0])
        series[entity_id] = points
    return series


def parse_history_error(payload: bytes, status: int) -> str:
    """Best-effort detail message for a failed history request."""
    try:
        body = json.loads(payload.decode("utf-8"))
        detail = body.get("message", "") if isinstance(body, dict) else ""
    except (json.JSONDecodeError, UnicodeDecodeError):
        detail = ""
    if detail:
        return f"HTTP {status}: {detail}"
    return f"HTTP {status} from Home Assistant history endpoint"


@dataclass(frozen=True)
class EntityResult:
    """Outcome of one entity fetch (see module docstring for kinds).

    ``attributes`` carries the entity's attributes from the same REST
    response (None when the request failed before parsing a state), so
    custom widgets can request attribute values without an extra request.
    """

    kind: str  # "ok" | "unusable" | "error"
    value: float | None = None
    unit: str | None = None
    detail: str = ""
    attributes: dict | None = None


@dataclass(frozen=True)
class HistoryResult:
    """Outcome of one history fetch (see module docstring for kinds)."""

    kind: str  # "ok" | "error"
    series: dict[str, list[tuple[float, float | None]]] = field(
        default_factory=dict
    )
    detail: str = ""


class HomeAssistantClient:
    """Minimal REST client for Home Assistant."""

    def __init__(self, base_url: str, token: str, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def get_value(self, entity_id: str) -> EntityResult:
        """Fetch one entity and classify the outcome. Never raises."""
        url = f"{self.base_url}/api/states/{entity_id}"
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return EntityResult(
                    "unusable",
                    detail=f"HTTP 404: {entity_id} does not exist in Home Assistant",
                )
            if exc.code in (401, 403):
                return EntityResult(
                    "error",
                    detail=f"HTTP {exc.code}: not authorized — check ha_token "
                    "in config/global.json",
                )
            return EntityResult(
                "error",
                detail=f"Home Assistant returned HTTP {exc.code} for {entity_id}",
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return EntityResult(
                "error",
                detail=f"could not reach Home Assistant at {self.base_url}: {exc}",
            )

        try:
            state = json.loads(payload.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            return EntityResult(
                "error",
                detail=f"invalid JSON from Home Assistant for {entity_id}: {exc}",
            )

        attributes = state.get("attributes")
        if not isinstance(attributes, dict):
            attributes = {}
        raw_state = state.get("state")
        if raw_state in (None, "unknown", "unavailable"):
            return EntityResult(
                "unusable",
                detail=f"{entity_id} state is {raw_state!r}",
                attributes=attributes,
            )
        try:
            value = float(raw_state)
        except (TypeError, ValueError):
            return EntityResult(
                "unusable",
                detail=f"{entity_id} state {raw_state!r} is not a number",
                attributes=attributes,
            )

        unit = attributes.get("unit_of_measurement")
        if not isinstance(unit, str):
            unit = None
        return EntityResult("ok", value=value, unit=unit, detail="",
                             attributes=attributes)

    def get_history(self, entity_ids: list[str],
                    seconds_back: float) -> HistoryResult:
        """Fetch state history for the given entities over a window ending
        now. Never raises; entities with no data are absent from series.
        """
        if not entity_ids:
            return HistoryResult("ok", series={}, detail="")
        now = datetime.datetime.now(datetime.timezone.utc)
        start = now - datetime.timedelta(seconds=seconds_back)
        query = urllib.parse.urlencode({
            "filter_entity_id": ",".join(entity_ids),
            "end_time": now.isoformat(),
            "minimal_response": "1",
            "no_attributes": "1",
        })
        url = (f"{self.base_url}/api/history/period/{start.isoformat()}"
               f"?{query}")
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = resp.read()
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            except OSError:
                pass
            return HistoryResult(
                "error", detail=parse_history_error(body, exc.code)
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return HistoryResult(
                "error",
                detail=(f"could not reach Home Assistant at {self.base_url}: "
                        f"{exc}"),
            )
        try:
            series = parse_history(payload)
        except ValueError as exc:
            return HistoryResult("error", detail=str(exc))
        return HistoryResult("ok", series=series, detail="")
