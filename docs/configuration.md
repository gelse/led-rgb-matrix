# Configuration

Configuration lives in two JSON files in `config/` under the **current
working directory** the program is started from. Start
`led-matrix-ha-display` from the directory that contains `config/` (the
repository root in a checkout, or any runtime directory with a `config/`
directory); there is no environment-variable or CLI override. Both files are
gitignored; the committed `.example` templates document every option:

```bash
cp config/global.json.example config/global.json     # HA URL, token, driver root
cp config/display.json.example config/display.json   # segments + widgets
# edit both files
```

## `config/global.json`

Connection and runtime settings:

- `ha_url` — Home Assistant base URL (must start with `http://` or `https://`).
- `ha_token` — Home Assistant long-lived access token (non-empty).
- `update_interval` — fetch cadence in seconds (number > 0): the start-to-start
  period of the background fetch thread.
- `led_matrix_driver_root` — **required**. Path to the root of the built
  `rpi-rgb-led-matrix` driver checkout (the directory containing
  `examples-api-use/ledcat` and `fonts/`). For the repository submodule this
  is `/absolute/path/to/led-rgb-matrix/third_party/rpi-rgb-led-matrix`, a fork
  of [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix).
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

## Validation

Configuration is validated strictly before anything is shown. Every problem
is reported in one run as:

```
config/display.json → segments[0] "battery": bottom_right[0]: 70 is outside the panel — must be between 0 and 63
```

i.e. file → list/entry → field → offending value → violated rule → fix hint.
Any config/environment problem exits with code 1 and displays nothing.
