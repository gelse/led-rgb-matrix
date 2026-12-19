"""Custom programmable widgets: loading, data values and hot reload.

A ``custom`` widget configuration references a standalone Python file under
``config/`` and names one widget class inside it. The core loads that file
itself at startup (and again whenever the file changes on disk), keeps one
class instance per widget entry, and feeds values fetched by the normal
fetcher into the instance's ``render(values, t)`` method.

Module restrictions (documented for users): the file is executed as a
standalone module with ``__package__ = ""``. Standard library modules and
the installed ``led_matrix_ha_display`` package are importable; relative
imports and package semantics are not, and ``sys.path`` is never changed —
helpers belong in the same file.

Reloading is all-or-nothing per source file: a new module is imported and
every widget instance built from that file is reconstructed successfully
before any of them replaces the currently running version. A failed reload
logs once per file modification and keeps the previous version running.
"""

from __future__ import annotations

import importlib.machinery
import itertools
import keyword
import logging
import re
import sys
import tokenize
import types
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from .config import config_dir
from .ha_client import ForecastDay

log = logging.getLogger(__name__)

# Same entity-id shape as validation/common.py; kept local so custom.py does
# not import the validation package (which imports the widgets package).
ENTITY_ID_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")

_mod_counter = itertools.count(1)


def is_valid_class_name(value: object) -> bool:
    """True for a usable Python class identifier (not a keyword)."""
    return (isinstance(value, str) and value.isidentifier()
            and not keyword.iskeyword(value))


class CustomLoadError(Exception):
    """A custom widget could not be loaded or failed its startup contract.

    ``message`` and ``hint`` are user-facing (validation error style);
    ``where`` is filled by the widget that failed, when known.
    """

    def __init__(self, message: str, hint: str | None = None,
                 *, where: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.where = where

    def __str__(self) -> str:  # pragma: no cover - convenience only
        return self.message


@dataclass(frozen=True)
class EntitySpec:
    """One declared entity value a custom widget needs."""

    entity_id: str
    source: str = "state"          # "state" | "attribute" | "weather_forecast"
    attribute: str | None = None
    forecast_type: str | None = None


@dataclass(frozen=True)
class DisplayValue:
    """One fetched value handed to a custom widget's ``render``.

    Always present in the same order as the widget class's ``entities()``
    list. ``value`` is a float only when ``kind == "ok"`` for state and
    attribute entries; weather forecast entries carry their days in
    ``forecast`` (empty unless ``kind == "ok"``). ``detail`` holds the
    failure explanation for non-``ok`` entries.
    """

    entity_id: str
    source: str
    attribute: str | None
    kind: str                       # "ok" | "unusable" | "error"
    value: float | None
    unit: str | None
    detail: str
    forecast: tuple[ForecastDay, ...] = ()


def spec_key(spec: EntitySpec) -> str:
    """Fetch/store key for one declared spec (matches the fetcher plan)."""
    if spec.source == "weather_forecast":
        forecast_type = spec.forecast_type or "daily"
        return f"forecast:{spec.entity_id}:{forecast_type}"
    return f"state:{spec.entity_id}"


# ---------------------------------------------------------------------------
# Source path resolution
# ---------------------------------------------------------------------------


def resolve_source(source: object, base_dir: Path | None = None) -> Path:
    """Resolve a configured ``source`` to a path under the config directory.

    Raises ``ValueError`` with a user-facing explanation when ``source`` is
    not a relative ``.py`` path that stays inside ``config/`` (symlink
    escape is rejected too). Existence is checked by the caller because the
    error wording depends on the context.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"source: {source!r} must be a non-empty path string")
    path = Path(source)
    if path.is_absolute():
        raise ValueError(
            f"source: {source!r} must be a relative path under config/"
        )
    if path.suffix != ".py":
        raise ValueError(
            f"source: {source!r} must point to a .py file"
        )
    base = (base_dir if base_dir is not None else config_dir()).resolve()
    resolved = (base / path).resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(
            f"source: {source!r} resolves outside config/ — "
            "use a path relative to config/ without escaping it"
        )
    return resolved


# ---------------------------------------------------------------------------
# Module loading
# ---------------------------------------------------------------------------


def _import_module(path: Path) -> tuple[str, ModuleType]:
    """Execute one source file as a fresh standalone module.

    Reading and compiling the source directly (no bytecode cache) ensures a
    reload always picks up the edited file even when its mtime and size
    match a previous version within the same second.
    """
    name = f"_led_matrix_custom_{next(_mod_counter)}"
    try:
        with tokenize.open(path) as fh:
            source = fh.read()
        code = compile(source, str(path), "exec")
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError) as exc:
        raise CustomLoadError(
            f"cannot read custom widget file {path}: "
            f"{type(exc).__name__}: {exc}",
            "fix the file and save it — the previous version keeps running",
        ) from exc

    module = types.ModuleType(name)
    module.__file__ = str(path)
    # No package: relative imports must fail explicitly, as documented.
    module.__package__ = ""
    module.__loader__ = None
    module.__spec__ = importlib.machinery.ModuleSpec(
        name, loader=None, origin=str(path)
    )
    sys.modules[name] = module
    try:
        exec(code, module.__dict__)
    except Exception as exc:
        sys.modules.pop(name, None)
        raise CustomLoadError(
            f"importing custom widget file {path} failed: "
            f"{type(exc).__name__}: {exc}",
            "fix the error in the module — the previous version keeps running",
        ) from exc
    return name, module


def _drop_module(module_name: str | None) -> None:
    if module_name:
        sys.modules.pop(module_name, None)


def _class_from_module(path: Path, module: ModuleType,
                       class_name: str) -> type:
    obj = getattr(module, class_name, None)
    if obj is None:
        raise CustomLoadError(
            f'class "{class_name}" not found in custom widget file {path}',
            "define the class or fix the \"class\" key in display.json",
        )
    if not isinstance(obj, type):
        raise CustomLoadError(
            f'"{class_name}" in custom widget file {path} is not a class',
            "name the widget class in the \"class\" key",
        )
    return obj


# ---------------------------------------------------------------------------
# Entity declaration / contract validation
# ---------------------------------------------------------------------------


_ENTITY_SPEC_KEYS = frozenset({
    "entity_id", "source", "attribute", "forecast_type",
})


def normalize_entity_specs(raw: object) -> tuple[EntitySpec, ...]:
    """Validate an ``entities()`` return value into immutable specs."""
    if not isinstance(raw, list):
        raise CustomLoadError(
            "entities() must return a list of entity configurations, got "
            f"{type(raw).__name__}",
            'e.g. return [{"entity_id": "sensor.x"}]',
        )
    specs: list[EntitySpec] = []
    seen: set[EntitySpec] = set()
    for j, entry in enumerate(raw):
        where = f"entities()[{j}]"
        if not isinstance(entry, dict):
            raise CustomLoadError(
                f"{where} must be an object, got {type(entry).__name__}",
                'e.g. {"entity_id": "sensor.x", "source": "state"}',
            )
        unknown = sorted(set(entry) - _ENTITY_SPEC_KEYS)
        if unknown:
            raise CustomLoadError(
                f"{where} has unknown key(s): {', '.join(unknown)}",
                "valid keys: entity_id, source, attribute, forecast_type",
            )
        entity_id = entry.get("entity_id")
        if not isinstance(entity_id, str) or not ENTITY_ID_RE.match(entity_id):
            raise CustomLoadError(
                f"{where} entity_id: {entity_id!r} is not a valid Home "
                "Assistant entity id",
                'expected e.g. "sensor.battery_capacity"',
            )
        source = entry.get("source", "state")
        if (not isinstance(source, str)
                or source not in ("state", "attribute",
                                  "weather_forecast")):
            raise CustomLoadError(
                f"{where} source: {source!r} must be \"state\", "
                "\"attribute\" or \"weather_forecast\"",
                'omit source for the numeric state, set "attribute" or '
                '"weather_forecast"',
            )
        attribute = entry.get("attribute")
        forecast_type = entry.get("forecast_type")
        if source == "attribute":
            if not isinstance(attribute, str) or not attribute.strip():
                raise CustomLoadError(
                    f"{where} attribute: {attribute!r} must be a non-empty "
                    "string when source is \"attribute\"",
                    'e.g. "attribute": "battery_level"',
                )
        elif "attribute" in entry:
            raise CustomLoadError(
                f"{where} attribute is only allowed when source is "
                "\"attribute\"",
                "remove attribute for a state or forecast value",
            )
        if source == "weather_forecast":
            if forecast_type is None:
                forecast_type = "daily"
            if forecast_type != "daily":
                raise CustomLoadError(
                    f"{where} forecast_type: {forecast_type!r} must be "
                    "\"daily\" (the only supported forecast type)",
                    'omit forecast_type or set it to "daily"',
                )
        elif "forecast_type" in entry:
            raise CustomLoadError(
                f"{where} forecast_type is only allowed when source is "
                "\"weather_forecast\"",
                "remove forecast_type",
            )
        spec = EntitySpec(
            entity_id=entity_id,
            source=source,
            attribute=attribute if source == "attribute" else None,
            forecast_type=(forecast_type
                           if source == "weather_forecast" else None),
        )
        if spec in seen:
            raise CustomLoadError(
                f"{where} duplicates an earlier entity configuration for "
                f"{entity_id}",
                "remove the duplicate entry",
            )
        seen.add(spec)
        specs.append(spec)
    return tuple(specs)


def instantiate_widget_class(cls: type, width: int, height: int,
                             params: dict) -> tuple[object, tuple[EntitySpec, ...]]:
    """Construct and contract-check one widget instance.

    Returns ``(instance, specs)`` or raises ``CustomLoadError``. The
    constructor receives the content-rect dimensions and a copy of the
    free-form ``params`` object (so instances and reloads cannot share a
    mutable config dict).
    """
    from copy import deepcopy

    class_name = getattr(cls, "__name__", "widget class")
    try:
        instance = cls(width, height, deepcopy(params))
    except Exception as exc:
        raise CustomLoadError(
            f"constructing {class_name}(width={width}, height={height}, "
            f"params) raised {type(exc).__name__}: {exc}",
            "the constructor signature must be "
            "__init__(self, width, height, params)",
        ) from exc

    entities = getattr(instance, "entities", None)
    if not callable(entities):
        raise CustomLoadError(
            f'class "{class_name}" has no callable entities() method',
            "add entities(self) returning a list of entity configurations",
        )
    render = getattr(instance, "render", None)
    if not callable(render):
        raise CustomLoadError(
            f'class "{class_name}" has no callable render() method',
            "add render(self, values, t) returning RGB24 bytes",
        )
    wants = getattr(instance, "wants_animation", None)
    if wants is not None and not callable(wants):
        raise CustomLoadError(
            f'class "{class_name}" has a non-callable wants_animation '
            "attribute",
            "define wants_animation(self) as a method, or omit it",
        )
    try:
        raw_specs = entities()
    except Exception as exc:
        raise CustomLoadError(
            f'{class_name}.entities() raised {type(exc).__name__}: {exc}',
            "fix entities() so it returns the list of entity configurations",
        ) from exc
    specs = normalize_entity_specs(raw_specs)
    return instance, specs


# ---------------------------------------------------------------------------
# Turning fetch results into renderer input
# ---------------------------------------------------------------------------


def _unusable(entity_id: str, source: str, attribute: str | None,
              detail: str, unit: str | None = None) -> DisplayValue:
    return DisplayValue(
        entity_id=entity_id, source=source, attribute=attribute,
        kind="unusable", value=None, unit=unit, detail=detail,
    )


def _attribute_value(spec: EntitySpec, result) -> DisplayValue:
    entity_id = spec.entity_id
    if result.kind == "error":
        return DisplayValue(
            entity_id, spec.source, spec.attribute, "error",
            None, None, result.detail,
        )
    attributes = getattr(result, "attributes", None)
    if not isinstance(attributes, dict):
        return _unusable(
            entity_id, spec.source, spec.attribute,
            result.detail or f"{entity_id} has no attributes",
        )
    unit = attributes.get("unit_of_measurement")
    if not isinstance(unit, str):
        unit = None
    if spec.attribute not in attributes:
        return _unusable(
            entity_id, spec.source, spec.attribute,
            f"{entity_id} has no attribute {spec.attribute!r}", unit,
        )
    raw = attributes[spec.attribute]
    if raw is None:
        return _unusable(
            entity_id, spec.source, spec.attribute,
            f"{entity_id} attribute {spec.attribute!r} is None", unit,
        )
    if isinstance(raw, str) and raw.strip().lower() in (
            "unknown", "unavailable"):
        return _unusable(
            entity_id, spec.source, spec.attribute,
            f"{entity_id} attribute {spec.attribute!r} is {raw!r}", unit,
        )
    if isinstance(raw, bool):
        return _unusable(
            entity_id, spec.source, spec.attribute,
            f"{entity_id} attribute {spec.attribute!r} is not numeric", unit,
        )
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return _unusable(
            entity_id, spec.source, spec.attribute,
            f"{entity_id} attribute {spec.attribute!r} {raw!r} is not numeric",
            unit,
        )
    return DisplayValue(
        entity_id, spec.source, spec.attribute, "ok", value, unit, "",
    )


def compute_values(specs: tuple[EntitySpec, ...],
                   results: dict[str, object]) -> list[DisplayValue] | None:
    """Build the ordered ``values`` list, or None until all data exists.

    ``results`` is keyed by :func:`spec_key` (the same keys the fetcher
    plan and store use).
    """
    if any(spec_key(spec) not in results for spec in specs):
        return None
    values: list[DisplayValue] = []
    for spec in specs:
        result = results[spec_key(spec)]
        if spec.source == "state":
            values.append(DisplayValue(
                entity_id=spec.entity_id,
                source=spec.source,
                attribute=None,
                kind=result.kind,
                value=result.value if result.kind == "ok" else None,
                unit=result.unit if result.kind == "ok" else None,
                detail=result.detail,
            ))
        elif spec.source == "attribute":
            values.append(_attribute_value(spec, result))
        else:
            forecast = (tuple(result.days)
                        if result.kind == "ok" else ())
            values.append(DisplayValue(
                entity_id=spec.entity_id,
                source=spec.source,
                attribute=None,
                kind=result.kind,
                value=None,
                unit=None,
                detail=result.detail,
                forecast=forecast,
            ))
    return values


# ---------------------------------------------------------------------------
# Shared module cache + reload manager
# ---------------------------------------------------------------------------


@dataclass
class _Source:
    path: Path
    class_name: str
    module_name: str
    module: ModuleType
    cls: type
    widgets: list


class CustomHub:
    """Owns custom widget modules for one runtime and handles reloads.

    The hub is shared by all custom widgets in a run: each source file is
    imported once, its class shared, and every widget entry gets its own
    class instance. ``poll()`` checks source mtimes and reloads changed
    files all-or-nothing across all widgets built from that file.
    """

    def __init__(self) -> None:
        self._sources: dict[Path, _Source] = {}
        self._failures: dict[tuple[Path, str], CustomLoadError] = {}
        self._last_seen: dict[Path, int | None] = {}

    def load_class(self, path: Path, class_name: str) -> tuple[str, type]:
        """Get the module name and class for one custom source file."""
        key = (path, class_name)
        failure = self._failures.get(key)
        if failure is not None:
            raise CustomLoadError(failure.message, failure.hint)

        source = self._sources.get(path)
        if source is not None:
            if source.class_name != class_name:
                raise CustomLoadError(
                    f'{path} already defines widget class '
                    f'"{source.class_name}"',
                    "only one widget class per file is allowed — move "
                    f'"{class_name}" into its own .py file',
                )
            return source.module_name, source.cls

        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError as exc:
            raise CustomLoadError(
                f"cannot read custom widget file {path}: {exc}",
                "check that the file exists under config/",
            ) from exc
        module_name: str | None = None
        try:
            module_name, module = _import_module(path)
            cls = _class_from_module(path, module, class_name)
        except CustomLoadError as exc:
            _drop_module(module_name)
            self._failures[key] = exc
            raise
        self._sources[path] = _Source(
            path=path, class_name=class_name, module_name=module_name,
            module=module, cls=cls, widgets=[],
        )
        self._last_seen[path] = mtime_ns
        return module_name, cls

    def register(self, widget) -> None:
        """Track a custom widget instance for reloads of its source file."""
        source = self._sources.get(widget.path)
        if source is None:
            return
        source.widgets.append(widget)

    def poll(self) -> bool:
        """Check source mtimes once; reload changed files.

        Returns True when at least one file reloaded successfully (so the
        caller should rebuild the fetch plan). Failures are logged once per
        detected change and keep the previous version running.
        """
        reloaded = False
        for path, source in list(self._sources.items()):
            try:
                mtime_ns: int | None = path.stat().st_mtime_ns
            except OSError:
                mtime_ns = None
            if self._last_seen.get(path) == mtime_ns:
                continue
            self._last_seen[path] = mtime_ns
            if mtime_ns is None:
                log.error(
                    'segment "%s": custom widget %s (%s): source file '
                    "disappeared — keeping the previous version",
                    source.widgets[0].segment.name if source.widgets else "?",
                    source.path.name, source.class_name,
                )
                continue
            try:
                self._reload_source(source, mtime_ns)
            except CustomLoadError as exc:
                hint = f" — {exc.hint}" if exc.hint else ""
                log.error(
                    'segment "%s": custom widget %s (%s) reload failed: '
                    "%s%s — keeping the previous version",
                    source.widgets[0].segment.name if source.widgets else "?",
                    source.path.name, source.class_name,
                    exc.message, hint,
                )
            else:
                reloaded = True
                log.info(
                    "custom widget %s (%s) reloaded",
                    source.path.name, source.class_name,
                )
        return reloaded

    def _reload_source(self, source: _Source, mtime_ns: int) -> None:
        """Stage a fresh class/instances for one file, swap only if all pass."""
        new_module_name: str | None = None
        try:
            new_module_name, new_module = _import_module(source.path)
            new_cls = _class_from_module(
                source.path, new_module, source.class_name
            )
            staged = []
            for widget in list(source.widgets):
                instance, specs = instantiate_widget_class(
                    new_cls, widget.width, widget.height, widget.params
                )
                staged.append((widget, instance, specs))
        except CustomLoadError:
            _drop_module(new_module_name)
            raise
        except Exception as exc:  # defensive: never let a reload crash loop
            _drop_module(new_module_name)
            raise CustomLoadError(
                f"reloading custom widget file {source.path} failed: "
                f"{type(exc).__name__}: {exc}",
                "fix the file and save it again",
            ) from exc

        old_module_name = source.module_name
        for widget, instance, specs in staged:
            widget._install_instance(instance, specs, new_module_name)
        source.module_name = new_module_name
        source.module = new_module
        source.cls = new_cls
        self._last_seen[source.path] = mtime_ns
        _drop_module(old_module_name)
