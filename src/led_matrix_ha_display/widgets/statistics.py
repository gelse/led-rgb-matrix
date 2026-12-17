"""statistics widget: line chart of up to 5 entities over a time window.

Data comes from Home Assistant's REST *history* endpoint — one request
per widget per update_interval — and is bucketed client-side (the REST
API has no statistics endpoint; recorder statistics are websocket-only).

Each bucket shows the time-weighted mean of its period (what HA's
"mean" does): a state counts for as long as it held. Buckets without
data stay gaps; a lone bucket is a single pixel; a series with no data
in the window is not drawn (logged once per outage).

Layout: chart area with faint horizontal gridlines (1/4, 1/2, 3/4) and,
when at least one entity has display_legend: true, a legend marquee
along the bottom: "● name" — dot in the series' colour, name in white,
scrolling at the shared ticker speed. Legend off => chart uses the whole
segment.

The last state holds until the next change (and to the window end), so
a sensor that simply did not change still shows a line; "unknown" and
"unavailable" states are holes (None) and break the line instead of
inventing a value.
"""

from __future__ import annotations

import logging
import time

from ..compositor import blit_mono, draw_line
from ..ha_client import EntityResult, HistoryResult
from ..segments import Segment
from ..text import MonoBitmap, error_sprite, load_font, unknown_sprite
from ..ticker import SPEED_PX_S

from .base import STALE, Widget, log as base_log
from . import base as _base_mod

log = logging.getLogger(__name__)

# Config vocabulary -> seconds (validation rejects anything else).
PERIOD_SECONDS = {
    "5min": 300,
    "15min": 900,
    "30min": 1800,
    "1hour": 3600,
}
PERIOD_TO_SHOW_SECONDS = {
    "6hour": 6 * 3600,
    "1day": 24 * 3600,
    "1week": 7 * 24 * 3600,
}
CHART_TYPES = {"line"}

DEFAULT_PERIOD = "15min"
DEFAULT_PERIOD_TO_SHOW = "1day"
DEFAULT_GRIDLINES = True
DEFAULT_GRIDLINES_BRIGHTNESS = 40

LEGEND_H = 8          # strip height: 7 px font + 1 blank row
LEGEND_GAP = 12       # blank pixels between two legend repetitions
DOT_PX = 3            # legend dot edge length
DOT_GAP = 2           # dots-to-name gap inside one legend entry
MAX_ENTITIES = 5


def bucket_series(points: list[tuple[float, float | None]],
                  window_start: float, bucket_s: float,
                  n_buckets: int) -> list[float | None]:
    """Time-weighted mean per bucket (see module docstring).

    points: [(epoch_seconds, value_or_None)] ascending — a step function
    where each state holds until the next one (the last holds to the
    window end). Buckets with no covered time are None.
    """
    means: list[float | None] = [None] * n_buckets
    if not points:
        return means
    n = len(points)
    i = 0
    for b in range(n_buckets):
        bs = window_start + b * bucket_s
        be = bs + bucket_s
        while i + 1 < n and points[i + 1][0] <= bs:
            i += 1
        acc = 0.0
        weight = 0.0
        j = i
        while j < n:
            t0 = points[j][0]
            if t0 >= be:
                break
            t1 = points[j + 1][0] if j + 1 < n else be
            seg_start = max(t0, bs)
            seg_end = min(t1, be)
            value = points[j][1]
            if seg_end > seg_start and value is not None:
                acc += value * (seg_end - seg_start)
                weight += seg_end - seg_start
            if t1 >= be:
                break
            j += 1
        if weight > 0:
            means[b] = acc / weight
    return means


class Statistics(Widget):
    """Line chart of one or more entities (HA statistics-card style)."""

    REQUIRED_KEYS = frozenset({"type", "segment", "entities"})
    OPTIONAL_KEYS = frozenset({
        "chart_type", "period", "period_to_show",
        "gridlines", "gridlines_brightness",
    })
    # This widget fetches history instead of entity states; main.py routes
    # it through client.get_history() rather than the state fetch path.
    NEEDS_HISTORY = True

    def __init__(self, cfg: dict, segment: Segment, *,
                 stale_after: float = 0.0,
                 stale_brightness: float = 128.0) -> None:
        super().__init__(cfg, segment, stale_after=stale_after,
                        stale_brightness=stale_brightness)
        # Grace tracking mirrors Widget; statistics drives grace from
        # history results rather than entity-state results.
        self.result = None
        self._last_ok_at = None
        self._last_ok_result = None
        self._expiry_logged = False
        self.period_seconds = PERIOD_SECONDS[
            cfg.get("period", DEFAULT_PERIOD)
        ]
        self.window_seconds = PERIOD_TO_SHOW_SECONDS[
            cfg.get("period_to_show", DEFAULT_PERIOD_TO_SHOW)
        ]
        self.n_buckets = self.window_seconds // self.period_seconds
        self.gridlines = bool(cfg.get("gridlines", DEFAULT_GRIDLINES))
        self.gridlines_brightness = int(
            cfg.get("gridlines_brightness", DEFAULT_GRIDLINES_BRIGHTNESS)
        )
        self.font = load_font()  # fail fast at build time, not mid-loop

        # Per-entity render state: (id, min, max, colour, name bitmap).
        self._series_cfg: list[tuple[str, float, float, tuple, MonoBitmap]] = []
        self._legend: list[tuple[tuple, MonoBitmap, int]] = []
        legend_w = 0
        for entity in cfg["entities"]:
            colour = tuple(entity["colour"])
            name_bmp = self.font.render_line(entity["name"])
            self._series_cfg.append((
                entity["entity_id"], entity["min"], entity["max"],
                colour, name_bmp,
            ))
            if entity["display_legend"]:
                entry_w = DOT_PX + DOT_GAP + name_bmp.w
                self._legend.append((colour, name_bmp, entry_w))
                legend_w += entry_w
        self._legend_cycle = legend_w + LEGEND_GAP if legend_w else 0
        self._legend_scrolling = self._legend_cycle > segment.width

        self._series: dict[str, list[float | None]] = {}
        # empty = no data yet (❓); error = history request failed (❌)
        self._state = "empty"
        self._missing: set[str] = set()

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------

    def update_history(self, result: HistoryResult) -> None:
        """Receive one history fetch; buckets series at fetch (wall) time."""
        where = f'statistics (segment "{self.segment.name}")'
        if result.kind == "error":
            if self._state != "error":
                log.warning("%s: %s", where, result.detail)
            self._state = "error"
            self.result = result  # type: ignore[assignment]
            # The last good series survives the error so the grace window
            # can still paint it (dimmed); the next ok result rebuilds it.
            self._dirty = True
            return
        self._mark_ok(result)
        self.result = result  # type: ignore[assignment]

        window_start = time.time() - self.window_seconds
        drawable: dict[str, list[float | None]] = {}
        for entity_id, min_v, max_v, _, _ in self._series_cfg:
            if entity_id in drawable:
                continue
            points = result.series.get(entity_id)
            if not points:
                continue
            means = bucket_series(
                points, window_start, self.period_seconds, self.n_buckets
            )
            if any(m is not None for m in means):
                drawable[entity_id] = means

        configured = {cfg[0] for cfg in self._series_cfg}
        missing = configured - set(drawable)
        for entity_id in sorted(missing - self._missing):
            log.warning("%s: %s: no data in window — omitting series",
                        where, entity_id)
        for entity_id in sorted(self._missing - missing):
            log.info("%s: %s: data available again", where, entity_id)
        self._missing = missing

        previous = self._state
        self._series = drawable
        self._state = "ok" if drawable else "empty"
        if previous == "error" and self._state != "error":
            log.info("%s: history available again", where)
        self._dirty = True

    # ------------------------------------------------------------------
    # Grace
    # ------------------------------------------------------------------

    def _stale_state(self) -> str:
        if self._painting_grace:
            # Inside the grace paint the result is already substituted with
            # the last good one — the paint itself is the stale frame.
            return STALE
        if self.stale_after <= 0 or self.result is None:
            return "live"
        if getattr(self.result, "kind", None) != "error":
            return "live"
        if self._last_ok_at is None:
            return "live"
        if _base_mod._now() - self._last_ok_at < self.stale_after:
            return STALE
        if not self._expiry_logged:
            self._expiry_logged = True
            where = f'segment "{self.segment.name}"'
            base_log.warning("%s: stale value expired after %ss — showing error",
                        where, int(self.stale_after))
        return "expired"

    # ------------------------------------------------------------------
    # Animation
    # ------------------------------------------------------------------

    def wants_animation(self) -> bool:
        """The legend marquee animates; a legend that fits stays static."""
        return super().wants_animation() or (
            bool(self._legend) and self._legend_scrolling
        )

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def _paint(self, t: float) -> bytes:
        width, height = self.segment.width, self.segment.height
        frame = bytearray(width * height * 3)
        if self._state == "error":
            # Inside the grace window the retained series still paints
            # (the base class dims it); otherwise the error sprite.
            if self._stale_state() == STALE:
                if not self._series:
                    self._draw_sprite(frame,
                                      lambda w, h: unknown_sprite(self.font, w, h),
                                      (255, 255, 255))
                    return bytes(frame)
            else:
                self._draw_sprite(frame, lambda w, h: error_sprite(w, h),
                                  (255, 0, 0))
                return bytes(frame)
        if self._state == "empty" or not self._series:
            self._draw_sprite(frame,
                              lambda w, h: unknown_sprite(self.font, w, h),
                              (255, 255, 255))
            return bytes(frame)

        legend_h = LEGEND_H if self._legend else 0
        chart_h = max(1, height - legend_h)

        if self.gridlines:
            grid = (self.gridlines_brightness,) * 3
            for frac in (1, 2, 3):
                y = chart_h * frac // 4
                if y < chart_h:
                    draw_line(frame, width, height, 0, y, width - 1, y, grid)

        for entity_id, min_v, max_v, colour, _ in self._series_cfg:
            means = self._series.get(entity_id)
            if means is None:
                continue
            points = self._to_points(means, min_v, max_v, width, chart_h)
            run: list[tuple[int, int]] = []
            for x, y in points + [(None, None)]:  # type: ignore[arg-type]
                if y is None:
                    if len(run) == 1:
                        draw_line(frame, width, height,
                                  run[0][0], run[0][1],
                                  run[0][0], run[0][1], colour)
                    for k in range(1, len(run)):
                        draw_line(frame, width, height,
                                  run[k - 1][0], run[k - 1][1],
                                  run[k][0], run[k][1], colour)
                    run = []
                else:
                    run.append((x, y))  # type: ignore[arg-type]

        if self._legend:
            self._draw_legend(frame, width, height, chart_h, t)
        return bytes(frame)

    def _to_points(self, means: list[float | None], min_v: float,
                   max_v: float, width: int,
                   chart_h: int) -> list[tuple[int, int | None]]:
        """Map bucket means to pixel positions (None = gap)."""
        n = len(means)
        if n == 0:
            return []
        if n > width:
            # More buckets than pixels: average per pixel column so gaps
            # survive at pixel resolution and the work stays O(width).
            sums = [0.0] * width
            counts = [0] * width
            for k, value in enumerate(means):
                if value is None:
                    continue
                col = k * width // n
                sums[col] += value
                counts[col] += 1
            xs = list(range(width))
            vals: list[float | None] = [
                sums[c] / counts[c] if counts[c] else None
                for c in range(width)
            ]
        elif n == 1:
            xs = [width // 2]
            vals = means
        else:
            xs = [round(k * (width - 1) / (n - 1)) for k in range(n)]
            vals = means

        span = max_v - min_v
        points: list[tuple[int, int | None]] = []
        for x, value in zip(xs, vals):
            if value is None:
                points.append((x, None))
                continue
            frac = (value - min_v) / span if span else 0.0
            y = chart_h - 1 - int(round(frac * (chart_h - 1)))
            points.append((x, max(0, min(chart_h - 1, y))))
        return points

    def _draw_legend(self, frame: bytearray, width: int, height: int,
                     chart_h: int, t: float) -> None:
        """Marquee the legend entries along the bottom strip."""
        y = chart_h + 1
        offset = 0
        if self._legend_scrolling:
            offset = int(t * SPEED_PX_S) % self._legend_cycle
            copies = (0, self._legend_cycle)
        else:
            copies = (0,)
        for copy in copies:
            x = -offset + copy
            for colour, name_bmp, entry_w in self._legend:
                if x + entry_w > 0 and x < width:
                    dot_y = y + (self.font.bbox_h - DOT_PX) // 2
                    for dy in range(DOT_PX):
                        draw_line(frame, width, height,
                                  x, dot_y + dy, x + DOT_PX - 1, dot_y + dy,
                                  colour)
                    blit_mono(frame, width, height, name_bmp.rows,
                              name_bmp.w, x + DOT_PX + DOT_GAP, y,
                              (255, 255, 255))
                x += entry_w

    def _draw_sprite(self, frame: bytearray, builder, colour_rgb) -> None:
        width, height = self.segment.width, self.segment.height
        bmp = builder(width, height)
        if bmp is None:
            log.warning(
                'segment "%s": too small for a status symbol — blank',
                self.segment.name,
            )
            return
        blit_mono(frame, width, height, bmp.rows, bmp.w,
                  (width - bmp.w) // 2, (height - bmp.h) // 2,
                  tuple(colour_rgb))
