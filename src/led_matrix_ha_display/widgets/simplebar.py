"""simplebar widget: bar with optional value text, horizontal or vertical.

Layout (all within the segment, stacked):
  - optional text line at the top (value + HA unit), static or ticker-scrolled
  - bar band below it:
      * horizontal (default): middle 50% of the remaining area vertically,
        side margins of ~6% (W//16), fill grows left -> right
      * vertical: middle 50% of the remaining area horizontally, a bottom
        margin of ~6% (H//16), fill grows bottom -> top
  - outline drawn on top of the fill

With show_value: false, orientation horizontal and no background, a full
matrix segment the geometry is identical to the milestone 1 renderer
(proven byte-for-byte in the tests).
"""

from __future__ import annotations

import logging

from ..compositor import blit_mono, interpolate_colour, scale_colour
from ..segments import Segment
from ..text import MonoBitmap, error_sprite, format_value, load_font, scale_bitmap, unknown_sprite
from ..ticker import Ticker

from .base import Widget

log = logging.getLogger(__name__)

DEFAULT_COLOUR = [0, 255, 0]
DEFAULT_BRIGHTNESS = 200
DEFAULT_BRIGHTNESS_GRADIENT = [100, 150, 200]
DEFAULT_ORIENTATION = "horizontal"
# Background of the bar band defaults to black at full strength: invisible,
# so existing configs keep their current look.
DEFAULT_BACKGROUND_COLOUR = [0, 0, 0]
DEFAULT_BACKGROUND_BRIGHTNESS = 255

ORIENTATIONS = ("horizontal", "vertical")

# Smallest text line height we will scale to (px), and the bar band floor.
MIN_TEXT_H = 3
GAP_PX = 1  # blank row between text line and bar area


class Simplebar(Widget):
    """A value shown as a growing bar (horizontal or vertical)."""

    REQUIRED_KEYS = frozenset({"type", "segment", "entity", "min", "max"})
    OPTIONAL_KEYS = frozenset({
        "colour", "outline", "brightness", "brightness_gradient",
        "colour_gradient", "show_value",
        "orientation", "background",
    })

    def __init__(self, cfg: dict, segment: Segment, *,
                 stale_after: float = 0.0,
                 stale_brightness: float = 128.0) -> None:
        super().__init__(cfg, segment, stale_after=stale_after,
                        stale_brightness=stale_brightness)
        self.min_value = cfg["min"]
        self.max_value = cfg["max"]
        self.colour = cfg.get("colour", DEFAULT_COLOUR)
        self.outline = cfg.get("outline", True)
        self.brightness = int(cfg.get("brightness", DEFAULT_BRIGHTNESS))
        self.brightness_gradient = cfg.get(
            "brightness_gradient", DEFAULT_BRIGHTNESS_GRADIENT
        )
        self.colour_gradient = cfg.get("colour_gradient", [])
        self.show_value = cfg.get("show_value", False)
        orientation = cfg.get("orientation", DEFAULT_ORIENTATION)
        self.orientation = (orientation if orientation in ORIENTATIONS
                            else DEFAULT_ORIENTATION)
        background = cfg.get("background") or {}
        self.background_colour = list(
            background.get("colour", DEFAULT_BACKGROUND_COLOUR))
        self.background_brightness = int(
            background.get("brightness", DEFAULT_BACKGROUND_BRIGHTNESS))
        self.font = load_font()  # fail fast at build time, not mid-loop
        self._text_warned = False

    # ------------------------------------------------------------------
    # Animation
    # ------------------------------------------------------------------

    def wants_animation(self) -> bool:
        bmp, _ = self._text_state()
        return super().wants_animation() or (
            bmp is not None and bmp.w > self.segment.width
        )

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def _paint(self, t: float) -> bytes:
        width, height = self.segment.width, self.segment.height
        frame = bytearray(width * height * 3)
        result = self.result

        if result is None or result.kind == "error":
            self._draw_sprite(frame, lambda w, h: error_sprite(w, h),
                              (255, 0, 0))
            return bytes(frame)
        if result.kind == "unusable":
            font = self.font
            self._draw_sprite(frame, lambda w, h: unknown_sprite(font, w, h),
                              (255, 255, 255))
            return bytes(frame)

        # A usable value: draw the bar, then the text line on top.
        text_bmp, text_h = self._text_state()
        left, right, top, bottom = self._layout(width, height, text_h)
        self._draw_bar(frame, width, result.value, left, right, top, bottom)

        if text_bmp is not None:
            self._text_warned = False
            colour = scale_colour([255, 255, 255], self.brightness)
            ticker = Ticker(text_bmp, width)
            if ticker.scrolling:
                ticker.draw(frame, width, height, 0, 0, t, colour)
            else:
                blit_mono(frame, width, height, text_bmp.rows, text_bmp.w,
                          0, 0, colour)
        elif self.show_value and not self._text_warned:
            self._text_warned = True
            log.warning(
                'segment "%s": value text does not fit (%d px high) — '
                "showing the bar without text",
                self.segment.name, height,
            )
        return bytes(frame)

    def _text_state(self) -> tuple[MonoBitmap | None, int]:
        """The value-text bitmap and its line height, or (None, 0).

        Returns (None, 0) when show_value is off, the value is unusable,
        or the segment is too short even for scaled-down text (which the
        painter logs once).
        """
        if not self.show_value:
            return None, 0
        result = self.result
        if result is None or result.kind != "ok":
            return None, 0

        natural_h = self.font.bbox_h
        floor = 3 if self.outline else 1
        bmp = self.font.render_line(format_value(result.value, result.unit))
        height = self.segment.height
        if height >= natural_h + GAP_PX + floor:
            return bmp, natural_h
        if height >= MIN_TEXT_H + GAP_PX + floor:
            target_h = height - GAP_PX - floor
            scaled = scale_bitmap(
                bmp, max(1, round(bmp.w * target_h / bmp.h)), target_h
            )
            return scaled, target_h
        return None, 0

    def _layout(self, width: int, height: int, text_h: int
                ) -> tuple[int, int, int, int]:
        """Bar rectangle (left, right, top, bottom) — all inclusive."""
        area_start = text_h + GAP_PX if text_h else 0

        if self.orientation == "vertical":
            # Top/bottom margin ~6% (H//16) below the text line; the bar
            # grows bottom -> top; horizontally centred in the middle 50%.
            margin = max(1, height // 16) if height >= 4 else 0
            band_top = area_start
            band_bottom = height - 1 - margin
            if band_bottom < band_top:
                band_bottom = band_top
                band_top = max(area_start, height - 2)
            left = width // 4
            right = min(width - width // 4, width - 1)
            if right < left:
                right = left
            return left, right, band_top, band_bottom

        # Horizontal: side margins ~6% (W//16); bar band vertically the
        # middle 50% of the area below the text line.
        margin = max(1, width // 16) if width >= 4 else 0
        left = margin
        right = width - max(1, margin)
        if right < left:
            right = left

        area_h = height - area_start
        if area_h < 1:
            area_start = max(0, height - 1)
            area_h = 1
        top = area_start + area_h // 4
        bottom = area_start + min(area_h - area_h // 4, area_h - 1)
        return left, right, top, bottom

    def _bar_colour_at(self, pos: float) -> tuple[list[int], int]:
        """Colour and brightness for the bar at a normalised position 0-1.

        Position 0 is where the fill starts (left for horizontal, bottom
        for vertical) and 1 is where it ends; gradients follow the fill.
        """
        if self.colour_gradient:
            col = interpolate_colour(self.colour_gradient, pos)
        else:
            col = list(self.colour)
        if self.brightness_gradient:
            col_brightness = interpolate_colour(
                [[b, b, b] for b in self.brightness_gradient], pos
            )[0]
        else:
            col_brightness = self.brightness
        return col, col_brightness

    def _draw_bar(self, frame: bytearray, width: int, value: float,
                  left: int, right: int, top: int, bottom: int) -> None:
        bar_width = right - left
        bar_height = bottom - top
        if bar_width <= 0 and bar_height <= 0:
            fill = 0.0
        elif self.max_value > self.min_value:
            fill = (value - self.min_value) / (self.max_value - self.min_value)
        else:
            fill = 0.0
        fill = max(0.0, min(1.0, fill))

        # Background of the bar band (not the whole segment), painted first
        # so the coloured fill grows on top of it. Scaled by its own
        # brightness; black default keeps the existing look (no band fill).
        bg_r, bg_g, bg_b = (int(c * self.background_brightness / 255)
                            for c in self.background_colour)
        if (bg_r, bg_g, bg_b) != (0, 0, 0):
            for y in range(top, bottom + 1):
                base = (y * width + left) * 3
                for x in range(left, right + 1):
                    i = base + (x - left) * 3
                    frame[i] = bg_r
                    frame[i + 1] = bg_g
                    frame[i + 2] = bg_b

        fill_px = int(round((bar_width if self.orientation == "horizontal"
                            else bar_height) * fill))

        if self.orientation == "vertical":
            # Bar grows bottom -> top: fill the bottom-most fill_px rows.
            fill_from = bottom - fill_px + 1
            for y in range(fill_from, bottom + 1):
                pos = (bottom - y) / max(1, bar_height - 1)
                col, col_brightness = self._bar_colour_at(pos)
                factor = col_brightness / 255.0
                r, g, b = (int(c * factor) for c in col)
                for x in range(left + 1, right):
                    i = (y * width + x) * 3
                    frame[i] = r
                    frame[i + 1] = g
                    frame[i + 2] = b
        else:
            # Bar grows left -> right.
            for x in range(left, left + fill_px):
                pos = (x - left) / max(1, bar_width - 1)
                col, col_brightness = self._bar_colour_at(pos)
                factor = col_brightness / 255.0
                r, g, b = (int(c * factor) for c in col)
                for y in range(top + 1, bottom):
                    i = (y * width + x) * 3
                    frame[i] = r
                    frame[i + 1] = g
                    frame[i + 2] = b

        if self.outline:
            # Drawn on top of the fill so it stays visible at the edges.
            white = bytes((255, 255, 255))
            for y in range(top, bottom + 1):
                for x in (left, right):
                    i = (y * width + x) * 3
                    frame[i:i + 3] = white
            for x in range(left, right + 1):
                for y in (top, bottom):
                    i = (y * width + x) * 3
                    frame[i:i + 3] = white

    def _draw_sprite(self, frame: bytearray, builder, colour_rgb) -> None:
        width, height = self.segment.width, self.segment.height
        bmp = builder(width, height)
        if bmp is None:
            log.warning(
                'segment "%s": too small for a status symbol — blank',
                self.segment.name,
            )
            return
        colour = scale_colour(list(colour_rgb), self.brightness)
        blit_mono(frame, width, height, bmp.rows, bmp.w,
                  (width - bmp.w) // 2, (height - bmp.h) // 2, colour)
