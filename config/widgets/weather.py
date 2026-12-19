"""Weather forecast test widget for the custom widget feature.

Displays the next N daily forecast rows from a Home Assistant weather entity
(via the custom widget ``weather_forecast`` source): a coloured weather
symbol, the forecast temperature (rounded whole degrees with ``°``) and the
precipitation amount (with ``mm``) per row. Only temperature, precipitation
and the condition symbol are shown.

Config example:
    {
      "type": "custom",
      "segment": "main",
      "source": "widgets/weather.py",
      "class": "Weather",
      "params": { "entity_id": "weather.home", "days": 5 }
    }

Params:
    entity_id (required string) — Home Assistant weather entity to query,
        e.g. "weather.home".
    days (integer, optional, default 5) — number of daily rows to show;
        invalid values fall back to 5.
"""

from led_matrix_ha_display.compositor import blit_mono
from led_matrix_ha_display.text import (
    error_sprite,
    format_value,
    load_font,
    unknown_sprite,
)

# Palette used by the procedural 10x10 weather icons.
_SUN = (255, 210, 0)
_SUN_PALE = (255, 240, 160)
_MOON = (240, 232, 170)
_CLOUD = (180, 190, 200)
_CLOUD_DARK = (135, 145, 160)
_FOG = (150, 160, 170)
_RAIN = (60, 150, 255)
_RAIN_LIGHT = (120, 195, 255)
_SNOW = (235, 248, 255)
_BOLT = (255, 235, 60)
_WIND = (165, 190, 205)
_WARN = (255, 70, 50)
_UNKNOWN = (210, 220, 230)

_TEMP_COLOUR = (235, 235, 235)
_PRECIP_COLOUR = (95, 175, 255)

_ICON_SIZE = 10


# ---------------------------------------------------------------------------
# Procedural 10x10 icon canvases
# ---------------------------------------------------------------------------


def _blank():
    return [[None] * _ICON_SIZE for _ in range(_ICON_SIZE)]


def _put(canvas, x, y, colour):
    if 0 <= x < _ICON_SIZE and 0 <= y < _ICON_SIZE:
        canvas[y][x] = colour


def _fill(canvas, x0, y0, x1, y1, colour):
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            _put(canvas, x, y, colour)


def _disc(canvas, cx, cy, radius, colour):
    for y in range(_ICON_SIZE):
        for x in range(_ICON_SIZE):
            if (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius:
                _put(canvas, x, y, colour)


def _cloud(canvas, colour=_CLOUD, dy=0):
    _fill(canvas, 4, 1 + dy, 5, 1 + dy, colour)
    _fill(canvas, 2, 2 + dy, 7, 2 + dy, colour)
    _fill(canvas, 1, 3 + dy, 8, 3 + dy, colour)
    _fill(canvas, 1, 4 + dy, 8, 4 + dy, colour)
    _fill(canvas, 2, 5 + dy, 7, 5 + dy, colour)


def _sun(canvas, cx=4, cy=4, colour=_SUN):
    _disc(canvas, cx, cy, 2.4, colour)
    for dx, dy in ((0, -4), (0, 4), (-4, 0), (4, 0),
                   (-3, -3), (3, -3), (-3, 3), (3, 3)):
        _put(canvas, cx + dx, cy + dy, colour)


def _drop(canvas, x, y):
    _put(canvas, x, y, _RAIN_LIGHT)
    _put(canvas, x, y + 1, _RAIN)


def _flake(canvas, cx, cy):
    for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
        _put(canvas, cx + dx, cy + dy, _SNOW)


def _icon_sunny():
    canvas = _blank()
    _sun(canvas)
    return canvas


def _icon_clear_night():
    canvas = _blank()
    _disc(canvas, 4, 4, 2.9, _MOON)
    _disc(canvas, 5.5, 3.2, 2.4, None)  # crescent cut-out
    _put(canvas, 8, 7, _SUN_PALE)
    _put(canvas, 7, 8, _SUN_PALE)
    return canvas


def _icon_partlycloudy():
    canvas = _blank()
    _sun(canvas, 3, 3)
    _cloud(canvas, dy=3)
    return canvas


def _icon_cloudy():
    canvas = _blank()
    _cloud(canvas)
    return canvas


def _icon_fog():
    canvas = _blank()
    _fill(canvas, 1, 2, 8, 2, _FOG)
    _fill(canvas, 2, 4, 9, 4, _FOG)
    _fill(canvas, 1, 6, 8, 6, _CLOUD)
    _fill(canvas, 2, 8, 9, 8, _CLOUD_DARK)
    return canvas


def _icon_rainy():
    canvas = _blank()
    _cloud(canvas)
    _drop(canvas, 2, 7)
    _drop(canvas, 5, 7)
    _drop(canvas, 8, 7)
    return canvas


def _icon_pouring():
    canvas = _blank()
    _cloud(canvas)
    for x in (0, 2, 4, 6, 8):
        _drop(canvas, x, 7)
    for x in (1, 3, 5, 7, 9):
        _drop(canvas, x, 6)
    return canvas


def _icon_snowy():
    canvas = _blank()
    _cloud(canvas)
    _flake(canvas, 2, 8)
    _flake(canvas, 6, 8)
    return canvas


def _icon_snowy_rainy():
    canvas = _blank()
    _cloud(canvas)
    _drop(canvas, 2, 7)
    _flake(canvas, 7, 8)
    return canvas


def _icon_hail():
    canvas = _blank()
    _cloud(canvas)
    for x, y in ((1, 7), (4, 8), (7, 7), (9, 9)):
        _put(canvas, x, y, _SNOW)
    return canvas


def _icon_lightning():
    canvas = _blank()
    for x, y in ((5, 5), (4, 6), (5, 6), (6, 6),
                 (4, 7), (5, 7), (3, 8), (4, 8), (3, 9)):
        _put(canvas, x, y, _BOLT)
    return canvas


def _icon_lightning_rainy():
    canvas = _blank()
    _cloud(canvas)
    for x, y in ((5, 5), (4, 6), (5, 6), (4, 7), (3, 8), (4, 8)):
        _put(canvas, x, y, _BOLT)
    _drop(canvas, 1, 8)
    _drop(canvas, 8, 8)
    return canvas


def _icon_windy():
    canvas = _blank()
    _fill(canvas, 1, 2, 7, 2, _WIND)
    _put(canvas, 8, 1, _WIND)
    _fill(canvas, 2, 5, 8, 5, _WIND)
    _put(canvas, 9, 6, _WIND)
    _fill(canvas, 1, 8, 6, 8, _WIND)
    return canvas


def _icon_windy_variant():
    canvas = _blank()
    _fill(canvas, 0, 2, 6, 2, _WIND)
    _put(canvas, 7, 3, _WIND)
    _fill(canvas, 3, 5, 9, 5, _WIND)
    _put(canvas, 2, 6, _WIND)
    _fill(canvas, 1, 8, 7, 8, _WIND)
    return canvas


def _icon_exceptional():
    canvas = _blank()
    _fill(canvas, 4, 2, 5, 6, _WARN)
    _fill(canvas, 4, 8, 5, 8, _WARN)
    return canvas


def _icon_unknown():
    canvas = _blank()
    _cloud(canvas, _CLOUD_DARK)
    _fill(canvas, 4, 7, 6, 7, _UNKNOWN)
    _put(canvas, 6, 8, _UNKNOWN)
    _fill(canvas, 4, 9, 5, 9, _UNKNOWN)
    return canvas


_ICON_BUILDERS = {
    "sunny": _icon_sunny,
    "clear-night": _icon_clear_night,
    "partlycloudy": _icon_partlycloudy,
    "cloudy": _icon_cloudy,
    "fog": _icon_fog,
    "rainy": _icon_rainy,
    "pouring": _icon_pouring,
    "snowy": _icon_snowy,
    "snowy-rainy": _icon_snowy_rainy,
    "hail": _icon_hail,
    "lightning": _icon_lightning,
    "lightning-rainy": _icon_lightning_rainy,
    "windy": _icon_windy,
    "windy-variant": _icon_windy_variant,
    "exceptional": _icon_exceptional,
}

_ICON_CACHE = {}


def _icon_canvas(condition):
    key = (condition or "").strip().lower()
    if key not in _ICON_BUILDERS:
        key = "unknown"
    canvas = _ICON_CACHE.get(key)
    if canvas is None:
        if key == "unknown":
            canvas = _icon_unknown()
        else:
            canvas = _ICON_BUILDERS[key]()
        _ICON_CACHE[key] = canvas
    return canvas


# ---------------------------------------------------------------------------
# Widget
# ---------------------------------------------------------------------------


class Weather:
    def __init__(self, width, height, params):
        self.width = width
        self.height = height
        entity_id = params.get("entity_id")
        if not isinstance(entity_id, str) or not entity_id.strip():
            raise ValueError(
                "Weather params.entity_id must be a non-empty string "
                'naming a weather entity, e.g. "weather.home"'
            )
        self.entity_id = entity_id.strip()
        days = params.get("days", 5)
        if (isinstance(days, bool) or not isinstance(days, int)
                or days < 1):
            days = 5
        self.days = days
        self.font = load_font()

    def entities(self):
        return [{
            "entity_id": self.entity_id,
            "source": "weather_forecast",
            "forecast_type": "daily",
        }]

    def _draw_sprite(self, frame, builder, colour):
        bmp = builder(self.width, self.height)
        if bmp is None:
            return
        blit_mono(
            frame, self.width, self.height, bmp.rows, bmp.w,
            (self.width - bmp.w) // 2,
            (self.height - bmp.h) // 2,
            colour,
        )

    def _draw_icon(self, frame, condition, x0, y0, size):
        canvas = _icon_canvas(condition)
        for dy in range(size):
            sy = dy * _ICON_SIZE // size
            row = canvas[sy]
            for dx in range(size):
                sx = dx * _ICON_SIZE // size
                colour = row[sx]
                if colour is None:
                    continue
                px = x0 + dx
                py = y0 + dy
                if 0 <= px < self.width and 0 <= py < self.height:
                    offset = (py * self.width + px) * 3
                    frame[offset] = colour[0]
                    frame[offset + 1] = colour[1]
                    frame[offset + 2] = colour[2]

    def render(self, values, t):
        frame = bytearray(self.width * self.height * 3)
        if not values:
            self._draw_sprite(frame, lambda w, h: unknown_sprite(
                self.font, w, h), (255, 255, 255))
            return bytes(frame)
        value = values[0]
        if value.kind == "error":
            self._draw_sprite(frame, error_sprite, (255, 0, 0))
            return bytes(frame)
        if value.kind != "ok" or not value.forecast:
            self._draw_sprite(frame, lambda w, h: unknown_sprite(
                self.font, w, h), (255, 255, 255))
            return bytes(frame)

        days = value.forecast[:self.days]
        row_h = self.height // self.days
        if row_h <= 0:
            return bytes(frame)
        icon_size = min(_ICON_SIZE, row_h, max(1, self.width // 6))
        x_icon = 2 if self.width >= 40 else 1
        x_temp = x_icon + icon_size + 1
        temp_col_w = 20 if self.width >= 40 else 0
        x_precip = x_temp + temp_col_w + 1

        for index, day in enumerate(days):
            row_top = index * row_h
            icon_y = row_top + (row_h - icon_size) // 2
            self._draw_icon(
                frame, day.condition, x_icon, icon_y, icon_size
            )
            temp_text = ("--" if day.temperature is None
                         else f"{int(round(day.temperature))}°")
            temp_bmp = self.font.render_line(temp_text)
            blit_mono(
                frame, self.width, self.height,
                temp_bmp.rows, temp_bmp.w,
                x_temp, row_top + (row_h - temp_bmp.h) // 2,
                _TEMP_COLOUR,
            )
            precip_text = ("--" if day.precipitation is None
                           else format_value(day.precipitation, "mm"))
            precip_bmp = self.font.render_line(precip_text)
            blit_mono(
                frame, self.width, self.height,
                precip_bmp.rows, precip_bmp.w,
                x_precip, row_top + (row_h - precip_bmp.h) // 2,
                _PRECIP_COLOUR,
            )
        return bytes(frame)
