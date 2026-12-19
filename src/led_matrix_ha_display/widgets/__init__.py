"""Widget registry: maps config `type` values to widget classes."""

from __future__ import annotations

from ..custom import CustomHub, CustomLoadError
from ..segments import Segment

from .alert import Alert
from .base import Widget
from .custom import CustomWidget
from .simplebar import Simplebar
from .slideshow import Slideshow
from .statistics import Statistics

WIDGET_TYPES: dict[str, type[Widget]] = {
    "alert": Alert,
    "custom": CustomWidget,
    "simplebar": Simplebar,
    "slideshow": Slideshow,
    "statistics": Statistics,
}


class CustomWidgetBuildError(Exception):
    """Startup contract errors for custom widgets (explained config errors)."""

    def __init__(self, problems: list) -> None:
        super().__init__("custom widget startup failed")
        self.problems = problems


def create_widget(cfg: dict, segment: Segment, *,
                  stale_after: float = 0.0,
                  stale_brightness: float = 128.0,
                  where: str | None = None,
                  custom_hub: CustomHub | None = None) -> Widget:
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
        children = []
        for index, sub in enumerate(cfg["content"]):
            child_where = (f"{where} content[{index}]" if where
                           else f"content[{index}]")
            children.append(create_widget(
                sub, segment, stale_after=stale_after,
                stale_brightness=stale_brightness,
                where=child_where, custom_hub=custom_hub,
            ))
        return cls(cfg, segment, children, stale_after=stale_after,
                   stale_brightness=stale_brightness)
    if cfg["type"] == "custom":
        return CustomWidget(
            cfg, segment, stale_after=stale_after,
            stale_brightness=stale_brightness,
            where=where, custom_hub=custom_hub,
        )
    if cfg["type"] == "alert":
        return Alert(
            cfg, segment, stale_after=stale_after,
            stale_brightness=stale_brightness,
            where=where, custom_hub=custom_hub,
        )
    return cls(cfg, segment, stale_after=stale_after,
               stale_brightness=stale_brightness)


def build_widgets(widget_cfgs: list[dict], segments: list[Segment], *,
                  stale_after: float = 0.0,
                  stale_brightness: float = 128.0,
                  custom_hub: CustomHub | None = None) -> list[Widget]:
    """Instantiate widgets; each renders in its segment's content rect
    (the segment minus its outline ring).  Segment names are preserved.

    Custom widget loading/contract failures are collected across top-level
    entries and raised as ``CustomWidgetBuildError`` (explained config
    errors, printed before the panel opens).
    """
    # Lazy import avoids a validation -> widgets -> validation cycle.
    from ..validation.common import DISPLAY_FILE, Problem  # noqa: PLC0415

    segment_map = {s.name: s for s in segments}
    hub = custom_hub if custom_hub is not None else CustomHub()
    widgets: list[Widget] = []
    problems: list = []
    for index, cfg in enumerate(widget_cfgs):
        where = f"widgets[{index}]"
        try:
            widgets.append(create_widget(
                cfg, segment_map[cfg["segment"]].content_rect(),
                stale_after=stale_after,
                stale_brightness=stale_brightness,
                where=where, custom_hub=hub,
            ))
        except CustomLoadError as exc:
            problems.append(Problem(
                DISPLAY_FILE, exc.where or where, exc.message, exc.hint,
            ))
    if problems:
        raise CustomWidgetBuildError(problems)
    return widgets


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
