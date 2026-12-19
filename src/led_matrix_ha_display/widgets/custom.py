"""custom widget: user-supplied Python class rendering a segment.

The class is instantiated once per widget entry and kept alive for the
whole run (its instance attributes persist between draw cycles). It
declares its entity needs up front via ``entities()``; the core fetcher
supplies one value per declaration to ``render(values, t)``, which returns
exactly ``width * height * 3`` raw RGB24 bytes.

Error handling mirrors the built-in widgets:

- any declared entity fetch result of kind ``error`` puts the widget into
  the core-managed error state (dimmed last good frame during the
  stale-while-error grace window, then the ❌ sprite);
- ``unusable`` values are passed through to ``render`` (renderer decides);
- exceptions from ``render``/``wants_animation`` or an invalid return
  value enter the same error state and are logged once per outage; the
  renderer is retried only on fresh values or after a reload;
- startup contract problems are reported by the loader as config errors.

The source file is polled for changes by :class:`CustomHub` (once per
second in the main loop); a reload replaces this widget's instance and
resets its runtime state in place, so container parents keep the same
object.
"""

from __future__ import annotations

import logging

from ..compositor import blit_mono
from ..custom import (
    CustomHub,
    CustomLoadError,
    compute_values,
    instantiate_widget_class,
    is_valid_class_name,
    resolve_source,
    spec_key,
)
from ..segments import Segment
from ..text import error_sprite

from . import base as _base
from .base import Widget

log = logging.getLogger(__name__)


def _dim_frame(frame: bytes, level: int) -> bytes:
    """Scale every colour byte by ``level / 255`` (exact integer maths)."""
    return bytes(b * level // 255 for b in frame)


def _normalize_frame(raw: object, width: int, height: int) -> bytes:
    """Validate a renderer's return value and normalise it to bytes."""
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ValueError(
            "render() must return bytes, bytearray or memoryview, got "
            f"{type(raw).__name__}"
        )
    frame = bytes(raw)
    expected = width * height * 3
    if len(frame) != expected:
        raise ValueError(
            f"render() returned {len(frame)} bytes, expected {expected} "
            f"({width}×{height}×3)"
        )
    return frame


class CustomWidget(Widget):
    """A widget backed by a user class in a file under ``config/``."""

    REQUIRED_KEYS = frozenset({"type", "segment", "source", "class"})
    OPTIONAL_KEYS = frozenset({"params"})
    CONTAINER = False
    NEEDS_HISTORY = False

    def __init__(self, cfg: dict, segment: Segment, *,
                 stale_after: float = 0.0,
                 stale_brightness: float = 128.0,
                 where: str | None = None,
                 custom_hub: CustomHub | None = None) -> None:
        super().__init__(cfg, segment, stale_after=stale_after,
                         stale_brightness=stale_brightness)
        self.source = cfg.get("source")
        self.class_name = cfg.get("class")
        self.params = cfg.get("params", {})
        self.where = where
        self._hub = custom_hub if custom_hub is not None else CustomHub()
        try:
            if not isinstance(self.source, str) or not self.source:
                raise CustomLoadError(
                    f"source: {self.source!r} must be a non-empty path string",
                    'use e.g. "widgets/my_widget.py" under config/',
                )
            if not is_valid_class_name(self.class_name):
                raise CustomLoadError(
                    f"class: {self.class_name!r} must be a valid Python "
                    "class name",
                    'e.g. "MyWidget"',
                )
            if not isinstance(self.params, dict):
                raise CustomLoadError(
                    f"params: {self.params!r} must be a JSON object",
                    'e.g. "params": {}',
                )
            path = resolve_source(self.source)
            if not path.is_file():
                raise CustomLoadError(
                    f"source file not found: config/{self.source}",
                    "create the file under config/ or fix the source path",
                )
            module_name, cls = self._hub.load_class(path, self.class_name)
            instance, specs = instantiate_widget_class(
                cls, segment.width, segment.height, self.params
            )
        except (ValueError, CustomLoadError) as exc:
            if isinstance(exc, CustomLoadError):
                raise CustomLoadError(
                    exc.message, exc.hint, where=where
                ) from exc
            raise CustomLoadError(
                str(exc), "use a .py file path relative to config/",
                where=where,
            ) from exc

        self.path = path
        self._module_name = module_name
        self._instance = instance
        self._specs = specs
        self._unique_keys = tuple(
            dict.fromkeys(spec_key(spec) for spec in specs)
        )
        self._results: dict[str, object] = {}
        self._subframe: bytes | None = None
        self._blank = bytes(segment.width * segment.height * 3)
        self._error_sprite_cache: bytes | None = None
        self._last_good_frame: bytes | None = None
        self._last_good_at: float | None = None
        self._render_failed = False
        self._render_failure_detail = ""
        self._outage_notified = False
        self._needs_initial_paint = True
        self._error_frame_shown = False
        self._hub.register(self)

    # ------------------------------------------------------------------
    # Fetch wiring (state path, one target per unique entity)
    # ------------------------------------------------------------------

    def fetch_entities(self) -> list[str]:
        """Entity IDs whose state responses this widget needs."""
        return list(dict.fromkeys(
            spec.entity_id for spec in self._specs
            if spec.source != "weather_forecast"
        ))

    def fetch_plan_items(self) -> list[tuple]:
        """Unique fetch requests in declaration order.

        Items are ``("state", entity_id)`` for state/attribute specs and
        ``("forecast", entity_id, forecast_type)`` for weather forecasts.
        """
        items: list[tuple] = []
        seen: set[tuple] = set()
        for spec in self._specs:
            if spec.source == "weather_forecast":
                item = ("forecast", spec.entity_id,
                        spec.forecast_type or "daily")
            else:
                item = ("state", spec.entity_id)
            if item not in seen:
                seen.add(item)
                items.append(item)
        return items

    @staticmethod
    def _subject(key: str) -> str:
        if key.startswith("state:"):
            return key[len("state:"):]
        return key

    def result_for(self, key: str):
        """Per-key equality-gate baseline (``state:<id>`` / forecast key)."""
        return self._results.get(key)

    def update(self, result, key: str | None = None) -> None:
        """Store one fetch result and allow a fresh render attempt."""
        if not isinstance(key, str) or not key:
            return
        self._results[key] = result
        self._dirty = True
        # Fresh values are the retry trigger for a previous render failure.
        self._render_failed = False
        self._render_failure_detail = ""
        self._error_frame_shown = False
        if getattr(result, "kind", None) == "error":
            self._note_outage(
                f"fetch error for {self._subject(key)}: "
                f"{getattr(result, 'detail', '')}"
            )

    def _install_instance(self, instance, specs, module_name: str) -> None:
        """Swap in a reloaded class instance, resetting all runtime state."""
        self._instance = instance
        self._specs = specs
        self._module_name = module_name
        self._unique_keys = tuple(
            dict.fromkeys(spec_key(spec) for spec in specs)
        )
        self._results = {}
        self._subframe = None
        self._error_sprite_cache = None
        self._last_good_frame = None
        self._last_good_at = None
        self._render_failed = False
        self._render_failure_detail = ""
        self._outage_notified = False
        self._needs_initial_paint = True
        self._error_frame_shown = False
        self._dirty = True

    # ------------------------------------------------------------------
    # Derived state
    # ------------------------------------------------------------------

    @property
    def width(self) -> int:
        return self.segment.width

    @property
    def height(self) -> int:
        return self.segment.height

    def _ready(self) -> bool:
        """True when every declared fetch key has produced a result."""
        return all(key in self._results for key in self._unique_keys)

    def _fetch_error_detail(self) -> str | None:
        for key in self._unique_keys:
            result = self._results.get(key)
            if result is not None and getattr(result, "kind", None) == "error":
                detail = getattr(result, "detail", "")
                return f"fetch error for {self._subject(key)}: {detail}"
        return None

    def _grace_active(self) -> bool:
        if self.stale_after <= 0 or self._last_good_frame is None:
            return False
        if self._last_good_at is None:
            return False
        return (_base._now() - self._last_good_at) < self.stale_after

    def _error_frame(self) -> bytes:
        if self._grace_active():
            level = int(self.stale_brightness)
            return _dim_frame(self._last_good_frame, level)
        if self._error_sprite_cache is None:
            frame = bytearray(self.width * self.height * 3)
            bmp = error_sprite(self.width, self.height)
            if bmp is not None:
                blit_mono(
                    frame, self.width, self.height,
                    bmp.rows, bmp.w,
                    (self.width - bmp.w) // 2,
                    (self.height - bmp.h) // 2,
                    (255, 0, 0),
                )
            self._error_sprite_cache = bytes(frame)
        self._error_frame_shown = True
        return self._error_sprite_cache

    # ------------------------------------------------------------------
    # Logging: one warning per outage, one info on recovery
    # ------------------------------------------------------------------

    def _note_outage(self, detail: str) -> None:
        if self._outage_notified:
            return
        self._outage_notified = True
        log.warning(
            'segment "%s": custom widget %s (%s): %s',
            self.segment.name, self.source, self.class_name, detail,
        )

    def _note_recovered(self) -> None:
        if not self._outage_notified:
            return
        self._outage_notified = False
        self._render_failed = False
        self._render_failure_detail = ""
        log.info(
            'segment "%s": custom widget %s (%s): value available again',
            self.segment.name, self.source, self.class_name,
        )

    def _enter_render_failure(self, exc: Exception) -> None:
        self._render_failed = True
        self._render_failure_detail = (
            f"render failed: {type(exc).__name__}: {exc}"
        )
        self._needs_initial_paint = False
        self._error_frame_shown = False
        self._note_outage(self._render_failure_detail)

    # ------------------------------------------------------------------
    # Animation / rendering
    # ------------------------------------------------------------------

    def _call_wants_animation(self) -> bool:
        method = getattr(self._instance, "wants_animation", None)
        if method is None:
            return False
        return bool(method())

    def wants_animation(self) -> bool:
        fetch_error = self._fetch_error_detail()
        if fetch_error is not None or self._render_failed:
            if not self._ready():
                return False
            if self._grace_active():
                return True
            # Ensure the ❌ frame is shown once after grace expires.
            return not self._error_frame_shown
        if self._needs_initial_paint and self._ready():
            return True
        if not self._ready():
            return False
        try:
            return self._call_wants_animation()
        except Exception as exc:
            self._enter_render_failure(exc)
            # Force one compose so the error frame/grace frame is shown.
            return True

    def render(self, t: float) -> bytes:
        if not self._ready():
            return self._blank

        fetch_error = self._fetch_error_detail()
        if fetch_error is not None:
            self._note_outage(fetch_error)
            return self._error_frame()
        if self._render_failed:
            return self._error_frame()

        dirty = self._dirty or self._subframe is None or (
            self._needs_initial_paint
        )
        if not dirty:
            try:
                animate = self._call_wants_animation()
            except Exception as exc:
                self._enter_render_failure(exc)
                return self._error_frame()
        else:
            animate = False

        if dirty or animate:
            values = compute_values(self._specs, self._results)
            if values is None:  # pragma: no cover - guarded by _ready()
                return self._blank
            try:
                raw = self._instance.render(values, t)
                frame = _normalize_frame(raw, self.width, self.height)
            except Exception as exc:
                self._enter_render_failure(exc)
                return self._error_frame()
            self._subframe = frame
            self._dirty = False
            self._needs_initial_paint = False
            self._last_good_frame = frame
            self._last_good_at = _base._now()
            self._error_frame_shown = False
            self._note_recovered()
        return self._subframe
