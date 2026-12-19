# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `custom` widget type: a freely programmable widget backed by a user-supplied
  Python class in a file under `config/` (`source`, `class`, optional
  free-form `params`), declaring entities via `entities()` and painting raw
  RGB24 frames in `render(values, t)`, with optional `wants_animation()`,
  stale-while-error/error isolation, explained startup contract errors and
  automatic mtime-polled all-or-nothing reloading.
- Custom widget `weather_forecast` entity source: declarative daily weather
  forecasts (`forecast_type: "daily"`, default) fetched by the core via Home
  Assistant's `weather.get_forecasts` action and exposed to `render` as
  `ForecastDay` entries (`datetime`, `condition`, `temperature`, `templow`,
  `precipitation`).
- Shipped custom test modules under `config/widgets/`: `color_radar.py`
  (animated rainbow radar, no entities) and `weather.py` (5-day weather
  symbols with temperature and precipitation); `config/display.json.example`
  is now a 30-second full-matrix slideshow cycling them.
- Installation / prerequisites documentation in `README.md` and a detailed
  configuration reference in `docs/configuration.md`.
- Multi-resolution alert symbols (`16x16`, `24x24`, `32x32`, `64x64`)
  generated from SVG sources via `tools/generate_symbols.py`, with
  per-symbol provenance in `symbols/manifest.json` and `SBOM.md`.
  ImageMagick is only needed to regenerate symbols, never at runtime.
- Per-alert `show_text` option (default `true`) to hide the text and let the
  symbol use the whole segment.
- GitHub Actions workflow (`.github/workflows/test.yml`) running the full test
  suite on Python 3.11–3.14 for pushes and pull requests.
- `third_party/rpi-rgb-led-matrix` git submodule pinned to the
  `gelse/rpi-rgb-led-matrix` fork of `hzeller/rpi-rgb-led-matrix`, plus
  `tools/update_driver_fork.py` to fast-forward and push the fork and commit
  submodule updates; documented in `README.md` and `LICENSE`.

### Changed
- Minimum supported Python version is now 3.11 (was 3.9).
- README installation instructions now install into a virtual environment
  (`.venv/`, gitignored) to avoid PEP 668 externally-managed-environment
  failures on Ubuntu.
- Removed the `led_matrix_driver_root` setting from `config/global.json`;
  the driver is resolved at the fixed relative path
  `third_party/rpi-rgb-led-matrix` under the working directory.
- Configuration is resolved from `config/` under the current working
  directory, and runtime alert symbol PPM assets are packaged with the
  module, so a non-editable `pip install .` works from any directory that
  contains `config/` and the built `third_party/rpi-rgb-led-matrix` driver.
- Project relicensed from MIT to GPL-2.0-only; the licence file and SBOM now
  document the GPL-2.0-only project licence and the GPL-2.0 driver
  fork/submodule setup.

## [0.1.0] — initial public release (unreleased)

### Added
- Milestone 1: battery capacity bar for `sensor.battery_capacity`,
  rendered byte-identical to the original renderer (golden-frame tests).
- Milestone 2: configurable segments and widgets:
  - `simplebar` — bar with optional scrolling value text, horizontal or
    vertical orientation, background, gradients.
  - `slideshow` — cycles child widgets inside one segment.
  - `statistics` — multi-series line chart from HA state history.
  - `alert` — usually invisible; shows active alerts with symbols and text,
    optional `no_alert_widget` fallback.
- Strict JSON config validation with explained, aggregated, fix-hinted
  error messages; unknown keys get did-you-mean suggestions.
- ❌/❓ failure sprites so runtime Home Assistant problems never kill the
  display.
- Stale-while-error grace window (`stale_after`, `stale_brightness`).
- Fetch/render decoupling: background fetcher thread, thread-safe
  `InMemoryStore`, revision-woken sync, equality-gated repaints.
- Automated test suite (stdlib only, no pytest).

### Changed
- Configuration moved from YAML to JSON (`config/global.json`,
  `config/display.json`).

### Notes
- Requires the `rpi-rgb-led-matrix` driver built from the pinned
  `third_party/rpi-rgb-led-matrix` submodule (a fork of
  `hzeller/rpi-rgb-led-matrix`) and a Raspberry Pi 3 with a Joy-It
  LED-Matrix01 panel.
- The driver checkout location is supplied via the mandatory
  `led_matrix_driver_root` field in `config/global.json` (no default path,
  no environment variable).
