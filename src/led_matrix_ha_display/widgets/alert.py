"""alert widget: usually invisible, shows configured alerts when active.

Each alert references a Home Assistant entity and a Python-expression
condition over the entity's value (variable ``x``, e.g. ``0 <= x <= 45``).
Active alerts cycle one after another for ``display_duration`` seconds
each (like a slideshow). While no alert is active the segment stays black
— unless an optional ``no_alert_widget`` is configured, which is shown
instead (e.g. a simplebar for normal operation).

An unreachable entity shows the ❌ sprite plus ``"<entity> offline"``
instead of its symbol, taking that alert's slot in the rotation.

Packaged symbols live in the package's ``symbols/<name>/<W>x<H>.ppm``
(PPM P6 — header + raw RGB24, trivial to parse with the stdlib, matches
the ledcat pipeline).
Every resolution of a symbol is loaded at build time: a missing directory,
an empty directory or an unparseable file fails fast. At draw time the
largest available resolution that fits the segment is chosen; symbols are
never scaled.

Condition expressions are evaluated with the ``ast`` module (never
``eval()`` of raw config text): only literals, the variable ``x``,
comparisons, boolean and arithmetic operators are allowed. Injection is
not a concern because the condition is a config value the operator
controls.
"""

from __future__ import annotations

import ast
import logging
import re
from pathlib import Path

from ..compositor import blit_mono, scale_colour
from ..segments import Segment
from ..ticker import Ticker
from ..text import MonoBitmap, error_sprite, load_font

from .base import Widget

log = logging.getLogger(__name__)

SYMBOLS_DIR = Path(__file__).resolve().parent.parent / "symbols"
DEFAULT_DISPLAY_DURATION = 2
MAX_TEXT_LINES = 2

# Resolution files inside a symbol directory, e.g. 24x24.ppm.
RESOLUTION_RE = re.compile(r"^(\d+)x(\d+)\.ppm$")
# Safe symbol directory names: a plain stem with no path separators or dots.
SAFE_SYMBOL_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
# Fit tolerance (px) per nominal resolution size: a resolution counts as
# fitting when the draw box is at least size - tolerance on both axes.
FIT_TOLERANCE = {8: 1, 16: 1, 24: 1, 32: 2, 64: 2}

# ---------------------------------------------------------------------------
# Safe condition evaluator: ast walk only, never eval() of raw config text.
# validation/widget_checks.py imports parse_condition_ast so config
# validation and runtime evaluation share one allowlist and accept exactly
# the same expressions.
# ---------------------------------------------------------------------------

_ALLOWED_NODE_TYPES = (
    ast.Expression, ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare,
    ast.Constant, ast.Name, ast.Load,
    # Operator nodes (comparison, bool, binary, unary)
    ast.cmpop, ast.boolop, ast.operator, ast.unaryop,
)
# Error message templates: callers keep their own wording while sharing the
# allowlist and traversal below.
_DEFAULT_CONDITION_MESSAGES = (
    "unsupported expression node: {name}",
    "unsupported variable {name!r}: only `x` is allowed",
)


class ConditionError(ValueError):
    """A condition expression that cannot be parsed or evaluated."""


def normalize_condition(expr: str) -> str:
    """Normalise C-style && / || as well as Python and/or."""
    return expr.replace("&&", " and ").replace("||", " or ")


def validate_condition_ast(
    node,
    *,
    error_cls: type[Exception] = ConditionError,
    messages: tuple[str, str] = _DEFAULT_CONDITION_MESSAGES,
) -> None:
    """Reject any AST node not in the shared safe allowlist."""
    node_message, variable_message = messages
    if not isinstance(node, _ALLOWED_NODE_TYPES):
        raise error_cls(node_message.format(name=type(node).__name__))
    if isinstance(node, ast.Name) and node.id != "x":
        raise error_cls(variable_message.format(name=node.id))
    for child in ast.iter_child_nodes(node):
        validate_condition_ast(
            child, error_cls=error_cls, messages=messages,
        )


def parse_condition_ast(
    expr: str,
    *,
    error_cls: type[Exception] = ConditionError,
    messages: tuple[str, str] = _DEFAULT_CONDITION_MESSAGES,
):
    """Normalise, parse and validate a condition expression; return its AST."""
    tree = ast.parse(normalize_condition(expr), mode="eval")
    validate_condition_ast(tree.body, error_cls=error_cls, messages=messages)
    return tree


def parse_condition(expr: str):
    """Parse a condition expression into an evaluator closure over ``x``.

    Only ``ast`` node types in the allowlist are accepted — no function
    calls, no attribute access, no variables other than ``x``.
    """
    try:
        tree = parse_condition_ast(expr)
    except SyntaxError as exc:
        raise ConditionError(f"condition {expr!r}: {exc}") from exc
    code = compile(tree, "<condition>", "eval")

    def evaluate(value) -> bool:
        try:
            return bool(eval(code, {"__builtins__": {}}, {"x": value}))
        except Exception as exc:
            raise ConditionError(
                f"condition {expr!r} failed for x={value!r}: {exc}"
            ) from exc

    return evaluate


# ---------------------------------------------------------------------------
# Symbol loading: PPM P6 (header + raw RGB24)
# ---------------------------------------------------------------------------

_HEADER_RE = re.compile(rb"P6\s+(\d+)\s+(\d+)\s+(\d+)\s")


class Symbol:
    """A loaded PPM P6 symbol: width, height, raw RGB24 pixels."""

    def __init__(self, path: Path) -> None:
        self.path = path
        data = path.read_bytes()
        match = _HEADER_RE.match(data)
        if not match:
            raise ValueError(
                f"{path.name}: not a valid PPM P6 file (bad header)"
            )
        self.width = int(match.group(1))
        self.height = int(match.group(2))
        maxval = int(match.group(3))
        if maxval != 255:
            raise ValueError(
                f"{path.name}: maxval {maxval} != 255 — only 8-bit PPM"
            )
        self.pixels = data[match.end():]
        expected = self.width * self.height * 3
        if len(self.pixels) < expected:
            raise ValueError(
                f"{path.name}: truncated payload ({len(self.pixels)} < "
                f"{expected} bytes)"
            )


def symbol_stem(name: str) -> str:
    """Normalise a configured symbol reference: strip a ``.ppm`` suffix."""
    return name[:-4] if name.endswith(".ppm") else name


def resolve_symbol_dir(name: str, symbols_dir: Path | None = None) -> Path:
    """Resolve ``name`` to a symbol directory contained in ``symbols_dir``.

    ``name`` must be a plain symbol stem (optionally with a ``.ppm``
    suffix); path separators, dots and absolute paths are rejected. The
    resolved directory must also stay inside the resolved ``symbols_dir``
    (so a symlink inside the symbols directory cannot escape it). Raises
    ``ValueError`` when either check fails.
    """
    stem = symbol_stem(name)
    if not SAFE_SYMBOL_NAME_RE.fullmatch(stem):
        raise ValueError(
            f"invalid symbol name {name!r}: use a plain name such as "
            '"battery_low" (letters, digits, _ or -, optional .ppm suffix)'
        )
    base = (SYMBOLS_DIR if symbols_dir is None else symbols_dir).resolve()
    path = (base / stem).resolve()
    if not path.is_relative_to(base):
        raise ValueError(
            f"invalid symbol name {name!r}: resolves outside the symbols "
            "directory"
        )
    return path


def _tolerance(symbol: Symbol) -> int:
    return FIT_TOLERANCE.get(max(symbol.width, symbol.height), 0)


def fits(symbol: Symbol, box_w: int, box_h: int) -> bool:
    """True when ``symbol`` fits the draw box within the size tolerance."""
    tol = _tolerance(symbol)
    return (box_w >= symbol.width - tol
            and box_h >= symbol.height - tol)


class SymbolSet:
    """All available resolutions of one symbol directory."""

    def __init__(self, name: str, path: Path) -> None:
        self.name = name
        self.path = path
        resolutions = []
        try:
            entries = sorted(path.iterdir())
        except OSError as exc:
            raise RuntimeError(
                f"symbol {name!r}: cannot read symbol directory {path}: "
                f"{exc} — check its permissions and contents"
            ) from exc
        for entry in entries:
            if not (entry.is_file() and RESOLUTION_RE.match(entry.name)):
                continue
            try:
                resolutions.append(Symbol(entry))
            except OSError as exc:
                raise RuntimeError(
                    f"symbol {name!r}: cannot read PPM file {entry}: {exc} — "
                    "check the file permissions"
                ) from exc
            except ValueError as exc:
                raise RuntimeError(
                    f"symbol {name!r}: malformed PPM file {entry}: {exc} — "
                    "regenerate the symbol PPMs with tools/generate_symbols.py"
                ) from exc
        if not resolutions:
            raise RuntimeError(
                f"symbol directory {path} has no <W>x<H>.ppm files — "
                "add or regenerate the symbol PPMs"
            )
        resolutions.sort(key=lambda s: (s.width * s.height, s.width,
                                        s.height, s.path.name))
        self.resolutions = resolutions

    def select(self, box_w: int, box_h: int) -> Symbol:
        """Largest resolution that fits the box; else the smallest."""
        fitting = [s for s in self.resolutions if fits(s, box_w, box_h)]
        if fitting:
            return fitting[-1]
        return self.resolutions[0]


def load_symbol(name: str) -> SymbolSet:
    """Load packaged ``symbols/<stem>/``, failing fast when missing/unparseable.

    Raises ``ValueError`` for unsafe symbol names or paths escaping the
    symbols directory, ``FileNotFoundError`` when the directory is absent,
    and ``RuntimeError`` for malformed or unreadable PPM files (main prints
    it and exits 1).
    """
    stem = symbol_stem(name)
    path = resolve_symbol_dir(name)
    if not path.is_dir():
        raise FileNotFoundError(
            f"symbol directory not found: {path} — add symbols/{stem}/<W>x<H>.ppm "
            "or fix the alert config"
        )
    return SymbolSet(stem, path)


# ---------------------------------------------------------------------------
# Widget
# ---------------------------------------------------------------------------


class Alert(Widget):
    """A usually-invisible widget that shows active alerts in rotation.

    When no alert is active, renders the optional ``no_alert_widget``
    (e.g. a simplebar) instead of a black segment.
    """

    REQUIRED_KEYS = frozenset({"type", "segment", "alerts",
                               "display_duration"})
    OPTIONAL_KEYS = frozenset({"no_alert_widget"})
    CONTAINER = False

    def __init__(self, cfg: dict, segment: Segment, *,
                 stale_after: float = 0.0,
                 stale_brightness: float = 128.0,
                 where: str | None = None,
                 custom_hub=None) -> None:
        super().__init__(cfg, segment, stale_after=stale_after,
                        stale_brightness=stale_brightness)
        self.display_duration = int(cfg["display_duration"])

        raw_alerts = cfg["alerts"]
        self.alerts: list[dict] = []
        for index, raw in enumerate(raw_alerts):
            where = f"alerts[{index}]"
            entity = raw["entity"]
            condition = parse_condition(raw["condition"])
            symbol = load_symbol(raw["symbol"])
            show_text = raw.get("show_text", True)
            if not isinstance(show_text, bool):
                raise ValueError(
                    f"{where}: show_text must be true or false"
                )
            self.alerts.append({
                "entity": entity,
                "condition": condition,
                "symbol": symbol,
                "text": raw["text"],
                "show_text": show_text,
                "where": where,
            })

        # Optional widget shown when no alert is active.
        self._no_alert_widget: Widget | None = None
        no_alert_cfg = cfg.get("no_alert_widget")
        if no_alert_cfg is not None:
            if not isinstance(no_alert_cfg, dict):
                raise ValueError(
                    "no_alert_widget must be a widget config object"
                )
            nested_type = no_alert_cfg.get("type")
            # Lazy import to avoid circular import with widgets package.
            from . import WIDGET_TYPES, create_widget  # noqa: PLC0415

            if nested_type not in WIDGET_TYPES:
                raise ValueError(
                    f"no_alert_widget: unknown widget type {nested_type!r}"
                )
            # Segment must match the alert's segment (decorative, like
            # slideshow children).
            nested_cfg = dict(no_alert_cfg)
            nested_cfg["segment"] = self.segment.name
            nested_where = (f"{where} no_alert_widget" if where
                            else "no_alert_widget")
            self._no_alert_widget = create_widget(
                nested_cfg, self.segment,
                stale_after=stale_after,
                stale_brightness=stale_brightness,
                where=nested_where,
                custom_hub=custom_hub,
            )

        # Last fetch result per entity id, keyed by "state:<entity>".
        self._results: dict[str, object] = {}
        self.font = load_font()  # fail fast at build time

    # ------------------------------------------------------------------
    # Fetch plan: Alert references only its own alert entities.
    # Entities inside no_alert_widget are discovered separately by the
    # fetcher (build_fetch_plan walks into no_alert_widget).
    # ------------------------------------------------------------------

    def fetch_entities(self) -> list[str]:
        """Entity IDs this widget needs via the state path."""
        return [alert["entity"] for alert in self.alerts]

    # ------------------------------------------------------------------
    # Update: store result per entity (no grace, no single result).
    # ------------------------------------------------------------------

    def _entity_id_for_key(self, key) -> str:
        if isinstance(key, str) and key.startswith("state:"):
            return key[len("state:"):]
        return self.alerts[0]["entity"] if self.alerts else ""

    def result_for(self, key: str):
        """Per-entity equality-gate baseline for ``state:<entity_id>``."""
        return self._results.get(self._entity_id_for_key(key))

    def update(self, result, key=None) -> None:
        """Store a fetch result keyed by "state:<entity_id>".

        Only alert entities are routed here; no_alert_widget entities
        are fetched and synced directly by the fetcher/sync decoupling.
        """
        self._results[self._entity_id_for_key(key)] = result
        self._dirty = True

    # ------------------------------------------------------------------
    # Animation: repaint while any alert is active (slideshow cycling)
    # or the no_alert_widget animates (ticker).
    # ------------------------------------------------------------------

    def wants_animation(self) -> bool:
        if self._active_alerts():
            return True
        if self._no_alert_widget is not None:
            return self._no_alert_widget.wants_animation()
        return False

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def _stale_state(self) -> str:
        """Alerts never use stale-while-error grace: offline shows at once."""
        return "live"

    def _paint(self, t: float) -> bytes:
        width, height = self.segment.width, self.segment.height
        frame = bytearray(width * height * 3)

        active = self._active_alerts()
        if active:
            # Round-robin over active alerts, each for display_duration
            # seconds.
            slot = int(t // self.display_duration) % len(active)
            alert = active[slot]
            entity_id = alert["entity"]
            result = self._results.get(entity_id)

            if result is None or getattr(result, "kind", None) != "ok":
                # Entity unreachable: ❌ + "<entity> offline"
                self._draw_offline(frame, width, height, entity_id)
            else:
                # Entity online and condition active: symbol + text below
                # (unless the alert hides its text).
                self._draw_symbol(frame, width, height, alert)
                if alert["show_text"]:
                    self._draw_text(frame, width, height, alert, t)
        elif self._no_alert_widget is not None:
            # No alert active: show the configured fallback widget.
            nested_frame = self._no_alert_widget.render(t)
            frame[:] = nested_frame

        return bytes(frame)

    def _active_alerts(self) -> list[dict]:
        """Alerts that should be in the rotation: online+condition true,
        or unreachable (error/unusable → shows offline indicator)."""
        active = []
        for alert in self.alerts:
            result = self._results.get(alert["entity"])
            if result is None:
                continue  # no data yet
            kind = getattr(result, "kind", None)
            if kind != "ok":
                # Unreachable: still active, shows ❌ + offline text.
                active.append(alert)
                continue
            try:
                if alert["condition"](result.value):
                    active.append(alert)
            except ConditionError:
                log.warning(
                    'segment "%s": %s: condition error — alert skipped',
                    self.segment.name, alert["where"],
                )
        return active

    def _draw_offline(self, frame: bytearray, width: int, height: int,
                      entity_id: str) -> None:
        """❌ sprite plus "<entity> offline" text, centred."""
        sprite = error_sprite(width, height)
        self._draw_sprite(frame, sprite, (255, 0, 0), width, height)
        text = f"{entity_id} offline"
        self._draw_text_lines(frame, width, height, [text], 0.0,
                              height // 2 + 4, (255, 0, 0))

    def _draw_symbol(self, frame: bytearray, width: int, height: int,
                     alert: dict) -> None:
        """Draw the best fitting resolution, centred and clipped to the box.

        With text shown the draw box is the upper third of the segment;
        with ``show_text: false`` it is the whole segment.
        """
        box_h = height // 3 if alert["show_text"] else height
        symbol = alert["symbol"].select(width, box_h)
        sw, sh = symbol.width, symbol.height
        sx = max(0, (width - sw) // 2)
        sy = max(0, (box_h - sh) // 2)
        draw_w = min(sw, width - sx)
        draw_h = min(sh, box_h - sy)
        for y in range(draw_h):
            base = ((sy + y) * width + sx) * 3
            src = (y * sw) * 3
            for x in range(draw_w):
                frame[base + x * 3] = symbol.pixels[src + x * 3]
                frame[base + x * 3 + 1] = symbol.pixels[src + x * 3 + 1]
                frame[base + x * 3 + 2] = symbol.pixels[src + x * 3 + 2]

    def _draw_text(self, frame: bytearray, width: int, height: int,
                   alert: dict, t: float) -> None:
        """Draw the alert text below the symbol: 1-2 lines, ticker-scroll."""
        text = alert["text"]
        lines = self._wrap_lines(text, width)
        lines = lines[:MAX_TEXT_LINES]  # cutoff if more than 2
        if not lines:
            return
        # Start text below the symbol area (upper third of segment).
        offset_y = height // 2 + 2
        line_h = self.font.bbox_h + 1
        for i, line_text in enumerate(lines):
            y = offset_y + i * line_h
            if y + self.font.bbox_h > height:
                break  # doesn't fit — cutoff
            bmp = self.font.render_line(line_text)
            ticker = Ticker(bmp, width)
            if ticker.scrolling:
                ticker.draw(frame, width, height, 0, y, t, (255, 255, 255))
            else:
                blit_mono(frame, width, height, bmp.rows, bmp.w, 0, y,
                          (255, 255, 255))

    def _wrap_lines(self, text: str, width: int) -> list[str]:
        """Wrap text to lines that fit the segment width."""
        words = text.split()
        if not words:
            return []
        lines = []
        current = words[0]
        for word in words[1:]:
            trial = current + " " + word
            if self.font.render_line(trial).w <= width:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
        return lines

    def _draw_text_lines(self, frame: bytearray, width: int, height: int,
                         lines: list[str], t: float, offset_y: int,
                         colour: tuple[int, int, int]) -> None:
        """Draw up to 2 static text lines at offset_y (used for offline)."""
        line_h = self.font.bbox_h + 1
        for i, line_text in enumerate(lines[:MAX_TEXT_LINES]):
            y = offset_y + i * line_h
            if y + self.font.bbox_h > height:
                break
            bmp = self.font.render_line(line_text)
            blit_mono(frame, width, height, bmp.rows, bmp.w,
                      (width - bmp.w) // 2, y, colour)

    def _draw_sprite(self, frame: bytearray, bmp: MonoBitmap, colour_rgb,
                     width: int, height: int) -> None:
        if bmp is None:
            return
        colour = scale_colour(list(colour_rgb), 255)
        blit_mono(frame, width, height, bmp.rows, bmp.w,
                  (width - bmp.w) // 2, (height - bmp.h) // 2, colour)
