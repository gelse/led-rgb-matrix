"""Per-widget value checks: generic keys, statistics and alert rules.

Extra validators registered in ``EXTRA_VALIDATORS`` share the signature
``(entry, where, problems, symbols_dir)``; statistics has no symbol
assets and ignores ``symbols_dir``.
"""

from __future__ import annotations

import difflib
from pathlib import Path

from ..custom import is_valid_class_name, resolve_source
from ..widgets import WIDGET_TYPES
from ..widgets.alert import (RESOLUTION_RE, parse_condition_ast,
                             resolve_symbol_dir, symbol_stem)
from ..widgets.statistics import (CHART_TYPES, MAX_ENTITIES, PERIOD_SECONDS,
                                  PERIOD_TO_SHOW_SECONDS)
from .common import (DEFAULT_SYMBOLS_DIR, DISPLAY_FILE, Problem, check_bool,
                     check_brightness, check_entity_id, check_rgb,
                     did_you_mean, is_int, is_number, missing_keys,
                     unknown_keys)


# ---------------------------------------------------------------------------
# Per-widget-type value checks (keys already validated against the type)
# ---------------------------------------------------------------------------


def validate_widget_values(entry: dict, where: str,
                           problems: list[Problem]) -> None:
    def add(message: str, hint: str | None = None) -> None:
        problems.append(Problem(DISPLAY_FILE, where, message, hint))

    if "entity" in entry:
        message = check_entity_id(entry["entity"], "entity")
        if message:
            add(message, 'expected e.g. "sensor.battery_capacity"')

    for key in ("min", "max"):
        if key in entry and not is_number(entry[key]):
            add(f"{key}: {entry[key]!r} must be a number",
                "the value range the bar maps onto, e.g. 0 and 100")
    if is_number(entry.get("min")) and is_number(entry.get("max")):
        if entry["min"] >= entry["max"]:
            add(f"min ({entry['min']}) must be less than max "
                f"({entry['max']})",
                "e.g. min 0, max 100")

    if "colour" in entry:
        message = check_rgb(entry["colour"], "colour")
        if message:
            add(message, 'e.g. [0, 255, 0] for green')

    if "colour_gradient" in entry:
        gradient = entry["colour_gradient"]
        if not isinstance(gradient, list):
            add(f"colour_gradient: {gradient!r} must be an array of [r, g, b]",
                'e.g. [[255, 0, 0], [0, 255, 0]] or [] to disable')
        else:
            for j, colour in enumerate(gradient):
                message = check_rgb(colour, f"colour_gradient[{j}]")
                if message:
                    add(message, 'e.g. [255, 0, 0]')
                    break

    for key in ("outline", "show_value"):
        if key in entry:
            message = check_bool(entry[key], key)
            if message:
                add(message)

    if "brightness" in entry:
        message = check_brightness(entry["brightness"], "brightness")
        if message:
            add(message)

    if "brightness_gradient" in entry:
        gradient = entry["brightness_gradient"]
        if not isinstance(gradient, list):
            add(f"brightness_gradient: {gradient!r} must be an array of "
                 "numbers 0-255",
                "e.g. [100, 150, 200] or [] to disable")
        else:
            for j, level in enumerate(gradient):
                message = check_brightness(level, f"brightness_gradient[{j}]")
                if message:
                    add(message)
                    break

    if "orientation" in entry:
        orientation = entry["orientation"]
        if (not isinstance(orientation, str)
                or orientation not in ("horizontal", "vertical")):
            add(f"orientation: {orientation!r} must be 'horizontal' or "
                "'vertical'",
                "default is horizontal")

    if "background" in entry:
        background = entry["background"]
        if not isinstance(background, dict):
            add(f"background: {background!r} must be an object with "
                "colour and brightness",
                'e.g. "background": { "colour": [40, 40, 40], '
                '"brightness": 100 }')
        else:
            for key in sorted(set(background) - {"colour", "brightness"}):
                add(f"background: unknown key {key!r}",
                    "valid keys: colour, brightness")
            if "colour" in background:
                message = check_rgb(background["colour"],
                                     "background.colour")
                if message:
                    add(message, 'e.g. "colour": [40, 40, 40]')
            if "brightness" in background:
                message = check_brightness(
                    background["brightness"], "background.brightness")
                if message:
                    add(message)


# ---------------------------------------------------------------------------
# statistics widget: period vocabulary, gridlines, entities[]
# ---------------------------------------------------------------------------

STATISTICS_ENTITY_KEYS = frozenset({
    "entity_id", "name", "colour", "min", "max", "display_legend",
})
STATISTICS_ENTITY_REQUIRED = STATISTICS_ENTITY_KEYS


def _value_hint(value, valid: list[str]) -> str:
    """valid-values hint with a did-you-mean for a close typo."""
    hint = "valid values: " + ", ".join(valid)
    if isinstance(value, str):
        match = difflib.get_close_matches(value, valid, n=1, cutoff=0.6)
        if match:
            hint += f' — did you mean "{match[0]}"?'
    return hint


def validate_statistics(entry: dict, where: str, problems: list[Problem],
                        symbols_dir: Path = DEFAULT_SYMBOLS_DIR) -> None:
    """Extra rules for statistics widgets (keys are already checked
    against the type's REQUIRED/OPTIONAL sets by the caller).
    """
    def add(message: str, hint: str | None = None,
            at: str | None = None) -> None:
        problems.append(Problem(DISPLAY_FILE, at or where, message, hint))

    if "chart_type" in entry:
        chart_type = entry["chart_type"]
        if not isinstance(chart_type, str) or chart_type not in CHART_TYPES:
            add(f"chart_type: {chart_type!r} is not a known chart type",
                _value_hint(chart_type, sorted(CHART_TYPES)))

    for key, vocabulary in (
        ("period", PERIOD_SECONDS),
        ("period_to_show", PERIOD_TO_SHOW_SECONDS),
    ):
        if key in entry:
            value = entry[key]
            if not isinstance(value, str) or value not in vocabulary:
                add(f"{key}: {value!r} is not a valid value",
                    _value_hint(value, list(vocabulary)))

    if "gridlines" in entry:
        message = check_bool(entry["gridlines"], "gridlines")
        if message:
            add(message)

    if "gridlines_brightness" in entry:
        message = check_brightness(entry["gridlines_brightness"],
                                    "gridlines_brightness")
        if message:
            add(message)

    if "entities" not in entry:
        return  # missing required key already reported by the caller
    entities = entry["entities"]
    example = ('{ "entity_id": "sensor.x", "name": "X", '
               '"colour": [0, 255, 0], "min": 0, "max": 100, '
               '"display_legend": false }')
    if not isinstance(entities, list):
        add(f"entities: {entities!r} must be an array",
            f'e.g. "entities": [ {example} ]')
        return
    if not entities:
        add("entities: must contain at least one entity",
            f"add one, e.g. {example}")
        return
    if len(entities) > MAX_ENTITIES:
        add(f"entities: {len(entities)} entries — at most {MAX_ENTITIES}",
            f"remove {len(entities) - MAX_ENTITIES}: each series needs its "
            "own colour and min/max")

    seen: dict[str, int] = {}
    for j, sub in enumerate(entities):
        sub_where = f"{where} entities[{j}]"
        if not isinstance(sub, dict):
            add(f"{sub!r} must be an object",
                f"e.g. {example}", at=sub_where)
            continue

        unknown_keys(sub, STATISTICS_ENTITY_KEYS, DISPLAY_FILE, sub_where,
                     problems)
        missing_keys(sub, STATISTICS_ENTITY_REQUIRED, DISPLAY_FILE, sub_where,
                     problems,
                     "every entity entry needs: "
                     + ", ".join(sorted(STATISTICS_ENTITY_KEYS)))

        entity_id = sub.get("entity_id")
        if "entity_id" in sub:
            message = check_entity_id(entity_id, "entity_id")
            if message:
                add(message,
                    'expected e.g. "sensor.battery_capacity"',
                    at=sub_where)
            elif entity_id in seen:
                add(f"entity_id: {entity_id!r} is listed twice "
                    f"(entities[{seen[entity_id]}])",
                    "each entity may appear once — remove the duplicate",
                    at=sub_where)
            else:
                seen[entity_id] = j

        if "name" in sub:
            name = sub["name"]
            if not isinstance(name, str) or not name.strip():
                add(f"name: {name!r} must be a non-empty string",
                    "shown in the legend ticker, e.g. \"Battery\"",
                    at=sub_where)

        if "colour" in sub:
            message = check_rgb(sub["colour"], "colour")
            if message:
                add(message, "e.g. [0, 255, 0] for green", at=sub_where)

        for key in ("min", "max"):
            if key in sub and not is_number(sub[key]):
                add(f"{key}: {sub[key]!r} must be a number",
                    "the y-range this series is scaled onto, e.g. 0 and 100",
                    at=sub_where)
        if is_number(sub.get("min")) and is_number(sub.get("max")):
            if sub["min"] >= sub["max"]:
                add(f"min ({sub['min']}) must be less than max "
                    f"({sub['max']})",
                    "e.g. min 0, max 100", at=sub_where)

        if "display_legend" in sub:
            message = check_bool(sub["display_legend"], "display_legend")
            if message:
                add(message,
                    "true = this series' name scrolls in the legend ticker",
                    at=sub_where)


ALERT_KEYS = frozenset({"entity", "condition", "symbol", "text",
                        "show_text"})
ALERT_REQUIRED = frozenset({"entity", "condition", "symbol", "text"})

# Condition allowlist and traversal are shared with runtime evaluation in
# alert.py; only the validation wording differs.
_ALERT_CONDITION_MESSAGES = (
    "unsupported node: {name}",
    "unsupported variable {name!r}: only `x` allowed",
)


def validate_alert(entry: dict, where: str, problems: list[Problem],
                   symbols_dir: Path = DEFAULT_SYMBOLS_DIR) -> None:
    """Extra rules for alert widgets (keys already checked against the
    type's REQUIRED/OPTIONAL sets by the caller)."""
    def add(message: str, hint: str | None = None,
            at: str | None = None) -> None:
        problems.append(Problem(DISPLAY_FILE, at or where, message, hint))

    example = ('{ "entity": "sensor.x", "condition": "0 <= x <= 45", '
               '"symbol": "battery_low", "text": "Battery low!" }')

    if "display_duration" not in entry:
        add('missing required key "display_duration"',
            "seconds each alert is shown, e.g. 2")
    else:
        dd = entry["display_duration"]
        if not is_int(dd) or dd < 1:
            add(f"display_duration: {dd!r} must be a whole number of "
                "seconds, at least 1",
                'e.g. "display_duration": 2')

    if "alerts" not in entry:
        add('missing required key "alerts"',
            'e.g. "alerts": [ { "entity": "sensor.x", ... } ]')
        return
    alerts = entry["alerts"]
    if not isinstance(alerts, list):
        add(f"alerts: {alerts!r} must be an array",
            f'e.g. "alerts": [ {example} ]')
        return
    if not alerts:
        add("alerts: must contain at least one alert",
            f"add one, e.g. {example}")
        return

    for j, sub in enumerate(alerts):
        sub_where = f"{where} alerts[{j}]"
        if not isinstance(sub, dict):
            add(f"{sub!r} must be an object", f"e.g. {example}", at=sub_where)
            continue

        unknown_keys(sub, ALERT_KEYS, DISPLAY_FILE, sub_where, problems)
        missing_keys(sub, ALERT_REQUIRED, DISPLAY_FILE, sub_where, problems,
                     "every alert needs: entity, condition, symbol, text")

        if "entity" in sub:
            message = check_entity_id(sub["entity"], "entity")
            if message:
                add(message,
                    'expected e.g. "sensor.battery_capacity"',
                    at=sub_where)

        if "condition" in sub:
            condition = sub["condition"]
            if not isinstance(condition, str) or not condition.strip():
                add(f"condition: {condition!r} must be a non-empty string",
                    'Python expression over the entity value `x`, '
                    'e.g. "0 <= x <= 45"',
                    at=sub_where)
            else:
                try:
                    parse_condition_ast(
                        condition,
                        error_cls=ValueError,
                        messages=_ALERT_CONDITION_MESSAGES,
                    )
                except SyntaxError as exc:
                    add(f"condition: {condition!r}: {exc}",
                        "valid Python expression over `x`",
                        at=sub_where)
                except ValueError as exc:
                    add(f"condition: {condition!r}: {exc}",
                        "only literals, `x`, comparisons, bool/arithmetic ops",
                        at=sub_where)

        if "symbol" in sub:
            symbol = sub["symbol"]
            if not isinstance(symbol, str) or not symbol:
                add(f"symbol: {symbol!r} must be a non-empty string",
                    'e.g. "battery_low"', at=sub_where)
            else:
                stem = symbol_stem(symbol)
                try:
                    symbol_dir = resolve_symbol_dir(symbol, symbols_dir)
                except ValueError:
                    add(f"symbol: {symbol!r} is not a valid symbol name",
                        "use a plain name from symbols/ (letters, digits, "
                        "_ or -; optional .ppm suffix)", at=sub_where)
                else:
                    if not symbol_dir.is_dir():
                        add(f"symbol: {symbol!r} not found in symbols/",
                            f"add symbols/{stem}/<W>x<H>.ppm (or use an "
                            "existing name in symbols/)", at=sub_where)
                    elif not any(
                        p.is_file() and RESOLUTION_RE.match(p.name)
                        for p in symbol_dir.iterdir()
                    ):
                        add(f"symbol: {symbol!r} has no resolution files in "
                            f"symbols/{stem}/",
                            "add at least one <W>x<H>.ppm (e.g. "
                            "24x24.ppm)", at=sub_where)

        if "text" in sub and not isinstance(sub["text"], str):
            add(f"text: {sub['text']!r} must be a string",
                "the message shown below the symbol", at=sub_where)

        if "show_text" in sub:
            message = check_bool(sub["show_text"], "show_text")
            if message:
                add(message,
                    "false hides the text and gives the symbol the whole "
                    "segment", at=sub_where)

    if "no_alert_widget" in entry:
        nested = entry["no_alert_widget"]
        if not isinstance(nested, dict):
            add(f"no_alert_widget: {nested!r} must be a widget config "
                "object",
                'e.g. { "type": "simplebar", "segment": "bottom", '
                '"entity": "sensor.x", "min": 0, "max": 100 }')
        else:
            nested_type = nested.get("type")
            if not isinstance(nested_type, str) or nested_type not in WIDGET_TYPES:
                add(f"no_alert_widget: type: {nested_type!r} must be a "
                    "known widget type",
                    "known types: " + ", ".join(sorted(WIDGET_TYPES)))
            else:
                # Segment must match the alert's segment (decorative,
                # like slideshow children).
                nested_seg = nested.get("segment")
                entry_seg = entry.get("segment")
                if (isinstance(nested_seg, str) and nested_seg
                        and isinstance(entry_seg, str) and entry_seg
                        and nested_seg != entry_seg):
                    add(f"no_alert_widget: segment: {nested_seg!r} must "
                        f"match the alert's segment {entry_seg!r}",
                        "the fallback widget renders in the same segment")


# ---------------------------------------------------------------------------
# custom widget: source file, class name, free-form params
# ---------------------------------------------------------------------------


def validate_custom(entry: dict, where: str, problems: list[Problem],
                    symbols_dir: Path = DEFAULT_SYMBOLS_DIR) -> None:
    """Extra rules for custom widgets (structural config only; the module
    itself is imported and contract-checked during widget build)."""
    def add(message: str, hint: str | None = None) -> None:
        problems.append(Problem(DISPLAY_FILE, where, message, hint))

    if "source" in entry:
        source = entry["source"]
        try:
            path = resolve_source(source)
        except ValueError as exc:
            add(str(exc), "use e.g. \"widgets/my_widget.py\" under config/")
        else:
            if not path.is_file():
                add(
                    f"source: {source!r} not found under config/",
                    f"create config/{source} or fix the source path",
                )

    if "class" in entry:
        class_name = entry["class"]
        if not is_valid_class_name(class_name):
            add(
                f"class: {class_name!r} must be a valid Python class name",
                'e.g. "MyWidget" (letters, digits, underscores; not a '
                "keyword)",
            )

    if "params" in entry and not isinstance(entry["params"], dict):
        add(
            f"params: {entry['params']!r} must be a JSON object",
            'free-form per-instance settings, e.g. "params": {"colour": '
            "[0, 255, 0]}",
        )


# Which widget types need value checks beyond the generic key/shape pass.
EXTRA_VALIDATORS = {
    "statistics": validate_statistics,
    "alert": validate_alert,
    "custom": validate_custom,
}
