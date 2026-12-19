# Configuration

Configuration lives in two JSON files in `config/` under the **current
working directory** the program is started from. Start
`led-matrix-ha-display` from the repository root (or a runtime directory that
also contains the built `third_party/rpi-rgb-led-matrix` driver); there is no
environment-variable or CLI override. Both files are gitignored; the
committed `.example` templates document every option:

```bash
cp config/global.json.example config/global.json     # HA URL, token
cp config/display.json.example config/display.json   # segments + widgets
# edit both files
```

## `config/global.json`

Connection and runtime settings:

- `ha_url` — Home Assistant base URL (must start with `http://` or `https://`).
- `ha_token` — Home Assistant long-lived access token (non-empty).
- `update_interval` — fetch cadence in seconds (number > 0): the start-to-start
  period of the background fetch thread.
The driver is not a config option: its `rpi-rgb-led-matrix` checkout is
always resolved at the fixed relative path `third_party/rpi-rgb-led-matrix`
under the current working directory (the repository submodule, a fork of
[hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)),
which must be built to provide `examples-api-use/ledcat` and `fonts/`.

- `stale_after` — optional, integer ≥ 0, default 120. Stale-while-error grace
  window in seconds; `0` disables the grace window.
- `stale_brightness` — optional, integer 0–255, default 128. Level the grace
  frame is scaled to: `0` shows a black frame, `255` keeps full brightness (no
  visual cue), `128` ≈ 50 %.

Guard on the **effective** `stale_after` value (the default 120 counts): a
`stale_after` greater than 0 must **exceed** `update_interval` — a grace window
at or below the fetch cadence could never appear — otherwise startup fails
with an explained error.

## Home Assistant token

Create a long-lived access token in Home Assistant under
**Profile → Security → Long-Lived Access Tokens** (older versions: **Profile →
Long-Lived Access Tokens**). The token lives only in `config/global.json`,
which is gitignored — never commit it.

## `config/display.json`

What to show:

- **`segments`** — named rectangles on the 64×64 panel (origin top-left,
  inclusive `bottom_right`); they must not overlap, not even on a border.
  Optional `outline`: a number 0–3 (default 0), or an object with **all
  three** keys `{"size": 0-3, "colour": [r,g,b], "brightness": 0-255}` — a
  ring drawn *inside* the segment (the widget's content shrinks to the
  remaining area), also drawn on segments without a widget. The number form is
  shorthand for white at brightness 255.
- **`widgets`** — one per segment (or none — an empty segment stays black).

### `simplebar`

A bar for `entity` scaled from `min` to `max`, with optional
`colour`/`colour_gradient`, `outline`, `brightness`/`brightness_gradient`, and
`show_value` (prints the value + HA unit above the bar; it ticker-scrolls when
too wide for the segment). Optional `orientation` (`"horizontal"` default, or
`"vertical"` — the fill grows bottom -> top and the bar sits in the middle half
of the segment width, with the value text still above it). Optional
`background` (`{"colour": [r,g,b], "brightness": 0-255}`) paints the bar band
behind the fill — default black/invisible, so it only affects the display when
explicitly configured; it never colours the whole segment.

### `slideshow`

Cycles child widgets inside its segment — `content` (required, at least one
widget config) shown in order, each for `duration` seconds (integer ≥ 1,
default 10), then wrapping back to the first. Every child must repeat the
slideshow's `segment` — the key is mandatory but its value is decorative
(validated at startup). All children are refreshed every fetch cycle, slides
switch instantly, and a `slideshow` inside `content` is rejected.

### `statistics`

A multi-series line chart (HA statistics-card style) computed from Home
Assistant state history — `entities` (required, 1–5 entries), each with
`entity_id`, `name`, `colour`, `min`/`max` (per-series y-range, `min < max`)
and `display_legend` (bool, whether the name scrolls in the bottom legend).
Optional: `period` bucket size (`5min|15min|30min|1hour`, default `15min`),
`period_to_show` window (`6hour|1day|1week`, default `1day`), `chart_type`
(only `line`), `gridlines` (default true) and `gridlines_brightness` (0–255,
default 40). Each bucket shows the time-weighted mean of the window slice; gaps
in the data break the line, a lone point is a single pixel, and a request
failure shows ❌. One history request per widget per fetch cycle.

### `alert`

Usually invisible — shows configured alerts only when active. `alerts`
(required, ≥1) each specify an `entity`, a Python-expression `condition` over
the entity's value (`x`, e.g. `"0 <= x <= 45"`), a `symbol` (symbol name,
i.e. the packaged `symbols/<name>/` directory; a trailing `.ppm` is accepted,
so both `"battery_low"` and `"battery_low.ppm"` work) and `text` shown below
it. An
alert may set `"show_text": false` (optional, default `true`) to hide its
text; the symbol then uses the whole segment instead of the upper third.
`display_duration` (required, integer seconds) is how long each active alert
is shown before rotating to the next (like a slideshow). While no alert is
active the segment stays black — unless an optional `no_alert_widget` is
configured, which is shown instead (e.g. a simplebar for normal operation).
The fallback widget renders in the same segment and is fetched/updated
independently. An unreachable alert entity shows ❌ plus
`"<entity> offline"` instead of the symbol, taking that alert's slot in the
rotation. Preshipped symbols live in the package at
`src/led_matrix_ha_display/symbols/<name>/<W>x<H>.ppm`
(alert, alert2, battery_low, check, cloud, contrast, delete, denied, drop,
exit, eye, fire, gear, glasswater, heart, lightning, lock, mail, moon, music,
no, noentry, onoff, phone, play, plus, question, recycle, repeat, snowflake,
square, star, sun, trash, triangle, unlock, zap); the widget picks the largest
resolution that fits and never scales. See
[symbols/README.md](../symbols/README.md) for the layout, selection rule,
manifest and how to add your own.

### `custom`

A `custom` widget delegates rendering to your own Python class in a file under
`config/`. Use it for anything the built-in widgets do not cover: custom
layouts, values derived from several entities, bespoke graphics, etc.

```json
{
  "type": "custom",
  "segment": "top",
  "source": "widgets/my_widget.py",
  "class": "MyWidget",
  "params": { "min": 0, "max": 100, "colour": [0, 255, 0] }
}
```

- `source` (required) — path to a single `.py` file, resolved relative to
  `config/` (so the example is `config/widgets/my_widget.py`). Absolute paths,
  non-`.py` files and paths escaping `config/` (including symlinks) are
  rejected. The file must exist at startup.
- `class` (required) — the name of the widget class in that file.
- **One widget class per file** is the rule: a second config entry using the
  same `source` with a different `class` is rejected. Reloading replaces the
  whole file, so unrelated widgets are not affected.
- `params` (optional) — a **free-form JSON object** whose purpose is
  per-instance configuration: one `.py` file can drive several segments or
  entries with different settings. The core does not interpret or validate its
  contents beyond requiring a JSON object; it is deep-copied and passed to the
  class constructor as the third argument (`{}` when omitted). Decide the keys
  your widget accepts and document them in the file itself.

#### Module restrictions

The file is loaded by path as a **standalone module** (`__package__ = ""`),
not as a package:

- The standard library and the installed `led_matrix_ha_display` package are
  importable.
- Relative imports (`from .foo import ...`) and package/`__init__.py`
  semantics are not supported, and the core never changes `sys.path`. Put
  helper functions in the same `.py` file.
- A file may define only **one widget class**; helper functions belong in
  the same file. Do not put other widget classes there — reloading the file
  would reload them too, which is why one widget class per file is required.

#### Class contract

```python
class MyWidget:
    def __init__(self, width: int, height: int, params: dict):
        ...

    def entities(self) -> list[dict]:
        ...

    def render(self, values, t: float) -> bytes:
        ...

    # optional
    def wants_animation(self) -> bool:
        ...
```

- The class is instantiated once per widget entry at startup and that
  **instance stays alive for the whole run**: instance attributes persist
  between draw cycles, and each widget entry has its own instance.
- `width`, `height` are the widget's content rectangle in pixels (the segment
  minus its outline ring); rendering uses local coordinates `0..width-1`,
  `0..height-1`.
- `entities()` is called once at startup (and after a reload) and returns a
  list of entity configurations declaring the Home Assistant values the widget
  needs. Each entry is a dict:
  - `entity_id` (required) — e.g. `"sensor.solax_battery_capacity"` or
    `"weather.home"` for a forecast.
  - `source` (optional) — `"state"` (default) for the entity's numeric state,
    `"attribute"` for one of its attributes, or `"weather_forecast"` for a
    weather entity's daily forecast.
  - `attribute` (required when `source` is `"attribute"`, rejected otherwise)
    — the attribute name, e.g. `"battery_level"`.
  - `forecast_type` (optional, only with `source == "weather_forecast"`) —
    `"daily"` is the only supported value (and the default); rejected for
    other sources.

  For state and attribute entries only a **single numeric value** is
  supported: a non-numeric or missing state/attribute becomes an `unusable`
  value, and a failed request becomes an `error` value. `weather_forecast`
  entries ask the core to call Home Assistant's `weather.get_forecasts`
  action (`POST /api/services/weather/get_forecasts?return_response=true`,
  HA 2024.3+) once per unique `(entity_id, forecast_type)` per cycle; the
  full daily list is passed through unchanged (the widget decides how many
  days to show). A missing/malformed forecast, an empty daily list or an
  unavailable entity is `unusable`; request/HTTP/JSON failures are `error`.
  Exact duplicate entries are rejected; an empty `entities()` list is allowed.
  The core fetches each unique request once per cycle and never asks custom
  code to talk to Home Assistant itself.
- `render(values, t)` computes the segment's pixels:
  - `values` is a list in the same order as `entities()` returned the specs.
    Each item is an immutable object with `entity_id`, `source`, `attribute`,
    `kind` (`"ok"`, `"unusable"` or `"error"`), `value` (float when
    `kind == "ok"` for state/attribute entries, otherwise `None`), `unit`,
    `detail` (failure text) and `forecast`.
  - `forecast` is a tuple of immutable `ForecastDay` entries — empty unless
    `source == "weather_forecast"` and `kind == "ok"`. Each `ForecastDay`
    has `datetime` (HA's ISO string or `None`), `condition` (HA condition
    string or `None`, e.g. `"sunny"`, `"partlycloudy"`, `"rainy"`),
    `temperature`, `templow` and `precipitation` (floats, or `None` for
    missing/non-numeric fields). Extra HA fields (wind, humidity, UV, ...)
    are dropped.
  - `t` is the number of seconds since the program started (monotonic), for
    animation.
  - Return the raw RGB24 frame: exactly `width * height * 3` bytes, row-major,
    top-left origin (`bytes`, `bytearray` or `memoryview` are accepted and
    normalised to `bytes`). Returning another type or the wrong length is a
    render failure.
- `wants_animation()` is optional. When present and returning `true`, `render`
  is called on every render-loop frame (~20 fps) with an advancing `t`; when
  absent or `false`, `render` runs only when fetched values change. A widget
  with no declared entities renders once at startup (and again after a reload).
  With declared entities, the first render waits until every declared entity
  has a result, so `values` always has one item per spec.

You can import drawing helpers from the installed package in your widget file,
for example `led_matrix_ha_display.compositor` (`blit_mono`, `scale_colour`,
`draw_line`, ...) and `led_matrix_ha_display.text` (`load_font`,
`error_sprite`, `unknown_sprite`, ...).

#### Errors and reloading

- Fetch failures are handled by the core like built-in widgets: if any declared
  entity result has `kind == "error"`, the last good frame is shown dimmed for
  `stale_after` seconds (scaled by `stale_brightness`), then the core draws ❌.
  One warning is logged per outage and one info message on recovery.
  `stale_after: 0` disables the grace window, so ❌ appears immediately.
- `unusable` values are passed to your `render` method (with `value=None`,
  and an empty `forecast` tuple for forecast entries); draw whatever you want
  for them (showing ❓ is recommended).
- An exception raised by `render` or `wants_animation`, or an invalid return
  value, is caught: the widget enters the same error state (dimmed last good
  frame during grace, then ❌), logs once per outage, and is retried only on a
  fresh fetch result or after a reload.
- Startup problems (missing file, import error, missing class, constructor or
  `entities()` failure, malformed declarations) fail fast as explained
  configuration errors before the panel opens.
- **Automatic reload:** source files are checked once per second by
  modification time. When one changes, the new module is loaded and every
  widget entry using that file is rebuilt with the same `width`, `height` and
  `params`; all-or-nothing per file. On success the new instances replace the
  old ones in place, runtime state/grace is fresh (old instance attributes are
  discarded) and changed `entities()` declarations are picked up by a rebuilt
  fetch plan. If the new file fails in any way, the previous version keeps
  running, one explained error is logged, and another reload is attempted only
  when the file changes again. Editing a source file never requires a restart.

#### Example

`config/widgets/threshold_bar.py`:

```python
class ThresholdBar:
    def __init__(self, width, height, params):
        self.width = width
        self.height = height
        self.min = params.get("min", 0)
        self.max = params.get("max", 100)
        self.colour = tuple(params.get("colour", (0, 255, 0)))

    def entities(self):
        return [{"entity_id": "sensor.solax_battery_capacity"}]

    def render(self, values, t):
        frame = bytearray(self.width * self.height * 3)
        value = values[0].value
        if values[0].kind != "ok" or value is None:
            return bytes(frame)  # consider drawing ❌/❓ helpers here
        frac = max(0.0, min(1.0, (value - self.min) / (self.max - self.min)))
        filled = int(frac * self.height)
        colour = bytes(self.colour)
        for y in range(self.height - filled, self.height):
            row = y * self.width * 3
            for x in range(self.width):
                frame[row + x * 3:row + x * 3 + 3] = colour
        return bytes(frame)
```

#### Shipped test modules

Two ready-to-run custom widget modules are included and referenced by
`config/display.json.example` (a full-matrix 30-second slideshow cycling
them):

- `config/widgets/color_radar.py` — class `ColorRadar`: a continuously
  rotating, concentric rainbow radar pattern filling the inscribed disc of
  the segment (black outside the disc). No Home Assistant entities, always
  animating. Optional `params.speed` (number, default `1.0`) scales the
  animation rate; invalid/non-positive values fall back to `1.0`.
- `config/widgets/weather.py` — class `Weather`: a 5-day vertical forecast
  list (rows in HA order) with a coloured procedural 10×10 weather symbol,
  rounded whole-degree temperature (`22°`, `-5°`) and precipitation amount
  (`0.5mm`) per row; unused rows stay black if fewer days are returned.
  Conditions map to sun/moon/cloudy/partly-cloudy/fog/rain/pouring/snow/
  snowy-rainy/hail/lightning/lightning-rainy/windy/windy-variant/
  exceptional symbols, with an unknown-condition fallback. Required
  `params.entity_id` names the HA `weather.*` entity; optional `params.days`
  (integer ≥ 1, default `5`) picks the number of rows sliced client-side
  from the full forecast list.

Example entries:

```json
{
  "type": "custom", "segment": "main",
  "source": "widgets/color_radar.py", "class": "ColorRadar",
  "params": { "speed": 1.0 }
}
```

```json
{
  "type": "custom", "segment": "main",
  "source": "widgets/weather.py", "class": "Weather",
  "params": { "entity_id": "weather.home", "days": 5 }
}
```

## Validation

Configuration is validated strictly before anything is shown. Every problem
is reported in one run as:

```
config/display.json → segments[0] "battery": bottom_right[0]: 70 is outside the panel — must be between 0 and 63
```

i.e. file → list/entry → field → offending value → violated rule → fix hint.
Any config/environment problem exits with code 1 and displays nothing.
