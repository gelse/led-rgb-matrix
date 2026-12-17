"""Widget registry: maps config `type` values to widget classes."""

from __future__ import annotations

from ..segments import Segment

from .alert import Alert
from .base import Widget
from .simplebar import Simplebar
from .slideshow import Slideshow
from .statistics import Statistics

WIDGET_TYPES: dict[str, type[Widget]] = {
    "alert": Alert,
    "simplebar": Simplebar,
    "slideshow": Slideshow,
    "statistics": Statistics,
}


def create_widget(cfg: dict, segment: Segment, *,
                  stale_after: float = 0.0,
                  stale_brightness: float = 128.0) -> Widget:
    """Instantiate the widget class named by cfg["type"] (validated first).

    Containers (slideshow) build their children here against the SAME
    segment, so child sub-frames line up with the container's.
    stale_after defaults to 0.0 (no grace) — main.py passes the effective
    config value; direct callers and tests keep the old behaviour.
    stale_brightness defaults to 128.0, the config default (validation
    substitutes it when global.json omits the key).
    """
    cls = WIDGET_TYPES[cfg["type"]]
    if cls.CONTAINER:
        children = [create_widget(sub, segment, stale_after=stale_after,
                                  stale_brightness=stale_brightness)
                    for sub in cfg["content"]]
        return cls(cfg, segment, children, stale_after=stale_after,
                   stale_brightness=stale_brightness)
    return cls(cfg, segment, stale_after=stale_after,
               stale_brightness=stale_brightness)


def build_widgets(widget_cfgs: list[dict], segments: list[Segment], *,
                  stale_after: float = 0.0,
                  stale_brightness: float = 128.0) -> list[Widget]:
    """Instantiate widgets; each renders in its segment's content rect
    (the segment minus its outline ring).  Segment names are preserved."""
    segment_map = {s.name: s for s in segments}
    return [
        create_widget(cfg, segment_map[cfg["segment"]].content_rect(),
                      stale_after=stale_after,
                      stale_brightness=stale_brightness)
        for cfg in widget_cfgs
    ]


def iter_leaves(widget: Widget, cfg: dict, *, paths: bool = False):
    """Yield (leaf_widget, leaf_cfg) pairs, descending into containers.

    The fetch/update fan-out walks these so hidden slides are fetched and
    updated exactly like visible ones. With paths=True each yield is
    (leaf_widget, leaf_cfg, relative_path): empty string at top level,
    then "content[i]" segments below a container — the validation-path
    vocabulary the fetch plan keys use.
    """
    if widget.CONTAINER:
        for index, (child, sub) in enumerate(zip(widget.children,
                                                 cfg["content"])):
            prefix = f"content[{index}]"
            for item in iter_leaves(child, sub, paths=paths):
                if paths:
                    leaf, leaf_cfg, leaf_path = item
                    suffix = f"/{leaf_path}" if leaf_path else ""
                    yield leaf, leaf_cfg, prefix + suffix
                else:
                    yield item
    elif paths:
        yield widget, cfg, ""
    else:
        yield widget, cfg
