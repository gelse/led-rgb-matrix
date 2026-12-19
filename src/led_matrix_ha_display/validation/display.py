"""Validation of display.json: segments, widgets, containers and outline."""

from __future__ import annotations

from pathlib import Path

from ..custom import resolve_source
from ..segments import MATRIX_WIDTH, Segment, format_pixel_range
from ..widgets import WIDGET_TYPES
from .common import (DISPLAY_FILE, Problem, check_brightness, check_coord,
                     check_rgb, is_int, missing_keys, unknown_keys)
from .widget_checks import EXTRA_VALIDATORS, validate_widget_values

DISPLAY_KEYS = frozenset({"segments", "widgets"})
SEGMENT_KEYS = frozenset({"name", "top_left", "bottom_right", "outline"})
SEGMENT_REQUIRED = frozenset({"name", "top_left", "bottom_right"})
OUTLINE_KEYS = frozenset({"size", "colour", "brightness"})
MAX_OUTLINE = 3  # segment outline thickness, pixels ("for now")


# ---------------------------------------------------------------------------
# display.json: segments
# ---------------------------------------------------------------------------


def _check_outline(value, label: str, problems: list[Problem]):
    """Validate a segment's outline field.

    Returns (size, colour, brightness) when valid, or None when the field
    is invalid (a Problem with file → entry → field → fix is appended).
    An absent field is handled by the caller (no outline).
    """
    if is_int(value):
        if not 0 <= value <= MAX_OUTLINE:
            problems.append(Problem(
                DISPLAY_FILE, label,
                f"outline: {value!r} is out of range — thickness must be an "
                f"integer between 0 and {MAX_OUTLINE}",
                'e.g. "outline": 2 (or omit the key for no outline)',
            ))
            return None
        return value, [255, 255, 255], 255

    if not isinstance(value, dict):
        problems.append(Problem(
            DISPLAY_FILE, label,
            f"outline: {value!r} must be an integer 0-{MAX_OUTLINE} or an "
            "object with size, colour and brightness",
            'e.g. "outline": 2 or "outline": { "size": 2, '
            '"colour": [255, 255, 255], "brightness": 255 }',
        ))
        return None

    n0 = len(problems)
    unknown_keys(value, OUTLINE_KEYS, DISPLAY_FILE, label, problems,
                 prefix="outline: ")
    missing_keys(value, OUTLINE_KEYS, DISPLAY_FILE, label, problems,
                 "the object form requires size, colour and brightness",
                 prefix="outline: ")

    if "size" in value:
        size = value["size"]
        if not is_int(size) or not 0 <= size <= MAX_OUTLINE:
            problems.append(Problem(
                DISPLAY_FILE, label,
                f"outline: size {size!r} must be an integer between 0 and "
                f"{MAX_OUTLINE}",
                'e.g. "size": 2',
            ))
    if "colour" in value:
        message = check_rgb(value["colour"], "outline.colour")
        if message:
            problems.append(Problem(
                DISPLAY_FILE, label, message, 'e.g. "colour": [255, 0, 0]',
            ))
    if "brightness" in value:
        message = check_brightness(value["brightness"], "outline.brightness")
        if message:
            problems.append(Problem(
                DISPLAY_FILE, label, message,
                "whole number 0-255; 255 = the colour at full strength",
            ))

    if len(problems) > n0:
        return None
    return value["size"], list(value["colour"]), value["brightness"]


def validate_segments(raw: dict, problems: list[Problem]) -> list[Segment]:
    unknown_keys(raw, DISPLAY_KEYS, DISPLAY_FILE, "config", problems)

    if "segments" not in raw:
        problems.append(Problem(
            DISPLAY_FILE, "config", 'missing required key "segments"',
            'add it, e.g. "segments": [] for an empty panel',
        ))
        return []
    entries = raw["segments"]
    if not isinstance(entries, list):
        problems.append(Problem(
            DISPLAY_FILE, "segments", f"{entries!r} must be an array",
            'e.g. "segments": [ { "name": "main", ... } ]',
        ))
        return []

    segments: list[Segment] = []
    valid: list[tuple[int, str, Segment]] = []  # (index, label, segment)
    seen_names: dict[str, int] = {}

    for i, entry in enumerate(entries):
        where = f"segments[{i}]"
        if not isinstance(entry, dict):
            problems.append(Problem(
                DISPLAY_FILE, where, f"{entry!r} must be an object",
                'e.g. { "name": "main", "top_left": [0, 0], '
                '"bottom_right": [63, 63] }',
            ))
            continue

        name = entry.get("name")
        has_name = isinstance(name, str) and bool(name)
        label = f'{where} "{name}"' if has_name else where

        unknown_keys(entry, SEGMENT_KEYS, DISPLAY_FILE, label, problems)
        missing_keys(entry, SEGMENT_REQUIRED, DISPLAY_FILE, label, problems,
                     "see display.json.example")

        if "name" in entry and not has_name:
            problems.append(Problem(
                DISPLAY_FILE, label if has_name else where,
                f"name: {name!r} must be a non-empty string",
                'e.g. "battery"',
            ))

        outline = (_check_outline(entry["outline"], label, problems)
                   if "outline" in entry else None)

        coords: dict[str, tuple[int, int]] = {}
        coords_ok = True
        for key in ("top_left", "bottom_right"):
            if key not in entry:
                coords_ok = False
                continue
            message = check_coord(entry[key], key)
            if message:
                coords_ok = False
                problems.append(Problem(
                    DISPLAY_FILE, label, message,
                    "coordinates are inclusive pixel positions, "
                    f"origin top-left, 0-{MATRIX_WIDTH - 1}",
                ))
            else:
                coords[key] = tuple(entry[key])

        if coords_ok and "top_left" in coords and "bottom_right" in coords:
            (x0, y0), (x1, y1) = coords["top_left"], coords["bottom_right"]
            if x0 > x1 or y0 > y1:
                problems.append(Problem(
                    DISPLAY_FILE, label,
                    f"rectangle is inverted: top_left {list(coords['top_left'])} "
                    f"is not at or above-left of bottom_right "
                    f"{list(coords['bottom_right'])}",
                    "swap the values so top_left <= bottom_right on both axes",
                ))
            else:
                seg = Segment(name if has_name else where, x0, y0, x1, y1)
                if outline is not None and outline[0] > 0:
                    size = outline[0]
                    max_size = (min(seg.width, seg.height) - 1) // 2
                    if size > max_size:
                        problems.append(Problem(
                            DISPLAY_FILE, label,
                            f"outline: size {size} leaves no room for content "
                            f"in a {seg.width}×{seg.height} segment",
                            f"reduce size to at most {max_size}",
                        ))
                    else:
                        seg = Segment(
                            seg.name, seg.x0, seg.y0, seg.x1, seg.y1,
                            outline_size=size,
                            outline_colour=tuple(outline[1]),
                            outline_brightness=outline[2],
                        )
                segments.append(seg)
                valid.append((i, label, seg))
                if has_name:
                    if name in seen_names:
                        problems.append(Problem(
                            DISPLAY_FILE, label,
                            f"duplicate segment name — segments[{seen_names[name]}]"
                            f' already uses "{name}"',
                            "give every segment a unique name",
                        ))
                    else:
                        seen_names[name] = i

    # Overlap: any shared pixel (border included) is fatal.
    for a in range(len(valid)):
        for b in range(a + 1, len(valid)):
            _, la, seg_a = valid[a]
            _, lb, seg_b = valid[b]
            overlap = seg_a.intersection(seg_b)
            if overlap is not None:
                problems.append(Problem(
                    DISPLAY_FILE,
                    f"{la} and {lb}",
                    "the two rectangles overlap on pixels "
                    f"{format_pixel_range(overlap)}",
                    "make them disjoint — segments may not share pixels, "
                    "not even a border",
                ))

    return segments


# ---------------------------------------------------------------------------
# display.json: widgets
# ---------------------------------------------------------------------------


def _check_widget_type(entry: dict, where: str,
                       problems: list[Problem]) -> tuple[object, bool]:
    """Report a missing, non-string or unknown ``type`` and report success."""
    wtype = entry.get("type")
    known_type = isinstance(wtype, str) and wtype in WIDGET_TYPES
    if "type" not in entry:
        problems.append(Problem(
            DISPLAY_FILE, where, 'missing required key "type"',
            "known types: " + ", ".join(sorted(WIDGET_TYPES)),
        ))
    elif not isinstance(wtype, str):
        problems.append(Problem(
            DISPLAY_FILE, where, f"type: {wtype!r} must be a string",
            "known types: " + ", ".join(sorted(WIDGET_TYPES)),
        ))
    elif not known_type:
        problems.append(Problem(
            DISPLAY_FILE, where, f'unknown widget type {wtype!r}',
            "known types: " + ", ".join(sorted(WIDGET_TYPES)),
        ))
    return wtype, known_type


def validate_widgets(raw: dict, segments: list[Segment],
                     problems: list[Problem], *,
                     symbols_dir: Path) -> list[dict]:
    if "widgets" not in raw:
        problems.append(Problem(
            DISPLAY_FILE, "config", 'missing required key "widgets"',
            'add it, e.g. "widgets": [] for an empty panel',
        ))
        return []
    entries = raw["widgets"]
    if not isinstance(entries, list):
        problems.append(Problem(
            DISPLAY_FILE, "widgets", f"{entries!r} must be an array",
            'e.g. "widgets": [ { "type": "simplebar", ... } ]',
        ))
        return []

    segment_names = {s.name for s in segments}
    # Raw names from the config, valid or not — to explain a dangling
    # reference when the segment itself failed validation above.
    defined_names = [
        e.get("name") for e in (raw.get("segments") or [])
        if isinstance(e, dict) and isinstance(e.get("name"), str) and e["name"]
    ]
    owner: dict[str, int] = {}
    widgets: list[dict] = []

    for i, entry in enumerate(entries):
        where = f"widgets[{i}]"
        if not isinstance(entry, dict):
            problems.append(Problem(
                DISPLAY_FILE, where, f"{entry!r} must be an object",
                'e.g. { "type": "simplebar", "segment": "main", ... }',
            ))
            continue

        wtype, known_type = _check_widget_type(entry, where, problems)

        # segment reference — checkable regardless of widget type
        seg_ref = entry.get("segment")
        seg_ok = True
        if "segment" not in entry:
            seg_ok = False
            problems.append(Problem(
                DISPLAY_FILE, where, 'missing required key "segment"',
                "known segments: " + (_names(segment_names) or "none defined"),
            ))
        elif not isinstance(seg_ref, str) or not seg_ref:
            seg_ok = False
            problems.append(Problem(
                DISPLAY_FILE, where, f"segment: {seg_ref!r} must be a string",
                "known segments: " + (_names(segment_names) or "none defined"),
            ))
        elif seg_ref not in segment_names:
            seg_ok = False
            if segment_names:
                hint = "known segments: " + _names(segment_names)
            elif defined_names:
                hint = ("segments are defined but none are valid ("
                        + ", ".join(defined_names)
                        + ") — fix the segments list above first")
            else:
                hint = "no segments are defined — add one to the segments list"
            problems.append(Problem(
                DISPLAY_FILE, where,
                f'segment: {seg_ref!r} does not exist',
                hint,
            ))

        if known_type:
            cls = WIDGET_TYPES[wtype]
            all_keys = cls.REQUIRED_KEYS | cls.OPTIONAL_KEYS
            unknown_keys(entry, all_keys, DISPLAY_FILE, where, problems)
            missing_keys(entry, cls.REQUIRED_KEYS, DISPLAY_FILE, where,
                         problems, "see display.json.example")
            validate_widget_values(entry, where, problems)
            if cls.CONTAINER:
                _validate_container(entry, where, problems, symbols_dir)
            validator = EXTRA_VALIDATORS.get(wtype)
            if validator is not None:
                validator(entry, where, problems, symbols_dir)

        # one widget per segment
        if seg_ok:
            if seg_ref in owner:
                problems.append(Problem(
                    DISPLAY_FILE, where,
                    f'segment "{seg_ref}" already has a widget '
                    f"(widgets[{owner[seg_ref]}])",
                    "each segment holds at most one widget — add another "
                    "segment or remove one widget",
                ))
            else:
                owner[seg_ref] = i
                widgets.append(entry)

    return widgets


def _names(names: set[str]) -> str:
    return ", ".join(sorted(names))


# ---------------------------------------------------------------------------
# display.json: one widget class per custom source file
# ---------------------------------------------------------------------------


def validate_custom_sources(raw_widgets: object,
                            problems: list[Problem]) -> None:
    """Reject two custom widget entries naming different classes for the
    same source file (reloads replace the whole file, so one widget class
    per file is the rule)."""
    if not isinstance(raw_widgets, list):
        return
    seen: dict[Path, tuple[str, str]] = {}

    def visit(entry: object, where: str) -> None:
        if not isinstance(entry, dict):
            return
        if entry.get("type") == "custom":
            source = entry.get("source")
            class_name = entry.get("class")
            if isinstance(source, str) and isinstance(class_name, str):
                try:
                    path = resolve_source(source)
                except ValueError:
                    pass
                else:
                    if path in seen:
                        first_class, first_where = seen[path]
                        if class_name != first_class:
                            problems.append(Problem(
                                DISPLAY_FILE, where,
                                f"source {source!r} defines widget class "
                                f'{class_name!r} but {first_where} already '
                                f'uses class {first_class!r} for the same '
                                "file",
                                "only one widget class per file is "
                                "allowed — move the other class into its "
                                "own .py file",
                            ))
                    else:
                        seen[path] = (class_name, where)
        content = entry.get("content")
        if isinstance(content, list):
            for j, sub in enumerate(content):
                visit(sub, f"{where} content[{j}]")
        nested = entry.get("no_alert_widget")
        if isinstance(nested, dict):
            visit(nested, f"{where} no_alert_widget")

    for i, entry in enumerate(raw_widgets):
        visit(entry, f"widgets[{i}]")


def _validate_container(entry: dict, where: str, problems: list[Problem],
                        symbols_dir: Path) -> None:
    """duration + content rules for container widgets (slideshow)."""
    if "duration" in entry:
        duration = entry["duration"]
        if not is_int(duration) or duration < 1:
            problems.append(Problem(
                DISPLAY_FILE, where,
                f"duration: {duration!r} must be a whole number of "
                "seconds, at least 1",
                'e.g. "duration": 10',
            ))
    _validate_content(entry, where, problems, symbols_dir)


def _validate_content(entry: dict, where: str, problems: list[Problem],
                      symbols_dir: Path) -> None:
    """Validate a container's content list: each entry a child widget.

    Children are validated like top-level widgets but are never
    registered in the one-widget-per-segment owner map — the container
    holds that slot — and their segment must match the container's
    (the key stays mandatory; its value is decorative).
    """
    if "content" not in entry:
        return  # missing required key already reported by the caller
    content = entry["content"]
    if not isinstance(content, list):
        problems.append(Problem(
            DISPLAY_FILE, where, f"content: {content!r} must be an array",
            'e.g. "content": [ { "type": "simplebar", ... } ]',
        ))
        return
    if not content:
        problems.append(Problem(
            DISPLAY_FILE, where,
            "content: must contain at least one widget",
            'add one, e.g. { "type": "simplebar", "entity": '
            '"sensor.x", "min": 0, "max": 100 }',
        ))
        return

    container_seg = entry.get("segment")
    for j, sub in enumerate(content):
        sub_where = f"{where} content[{j}]"
        if not isinstance(sub, dict):
            problems.append(Problem(
                DISPLAY_FILE, sub_where, f"{sub!r} must be an object",
                'e.g. { "type": "simplebar", ... }',
            ))
            continue

        # type — same three branches as top-level widgets
        wtype, known_type = _check_widget_type(sub, sub_where, problems)

        # segment — required, a string, and equal to the container's
        if "segment" not in sub:
            problems.append(Problem(
                DISPLAY_FILE, sub_where, 'missing required key "segment"',
                "sub-widget segments are decorative — they must match "
                "the slideshow's segment",
            ))
        elif not isinstance(sub["segment"], str) or not sub["segment"]:
            problems.append(Problem(
                DISPLAY_FILE, sub_where,
                f"segment: {sub['segment']!r} must be a string",
                "sub-widget segments must match the slideshow's segment",
            ))
        elif (isinstance(container_seg, str) and container_seg
              and sub["segment"] != container_seg):
            problems.append(Problem(
                DISPLAY_FILE, sub_where,
                f"segment: {sub['segment']!r} must match the slideshow's "
                f"segment {container_seg!r}",
                f"sub-widget segments are decorative — set them to "
                f"{container_seg!r}",
            ))

        if not known_type:
            continue
        cls = WIDGET_TYPES[wtype]
        if cls.CONTAINER:
            plain = [name for name, klass in sorted(WIDGET_TYPES.items())
                     if not klass.CONTAINER]
            problems.append(Problem(
                DISPLAY_FILE, sub_where,
                f"type: {wtype!r} is not allowed inside content",
                "nest plain widgets only (known types: "
                + ", ".join(plain) + ")",
            ))
            continue
        all_keys = cls.REQUIRED_KEYS | cls.OPTIONAL_KEYS
        unknown_keys(sub, all_keys, DISPLAY_FILE, sub_where, problems)
        # segment handled above with slideshow-aware hints; type is
        # reported by the type branch above
        missing_keys(sub, cls.REQUIRED_KEYS - {"segment", "type"},
                     DISPLAY_FILE, sub_where, problems,
                     "see display.json.example")
        validate_widget_values(sub, sub_where, problems)
        validator = EXTRA_VALIDATORS.get(wtype)
        if validator is not None:
            validator(sub, sub_where, problems, symbols_dir)
