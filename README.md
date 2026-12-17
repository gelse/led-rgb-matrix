# led-matrix-ha-display

Display Home Assistant sensor data on a 64×64 RGB LED matrix connected to a
Raspberry Pi 3.

## TL;DR — install and run

1. Build the LED driver (provides `ledcat` and the BDF fonts):

   ```bash
   git clone https://github.com/hzeller/rpi-rgb-led-matrix.git
   cd rpi-rgb-led-matrix && make
   ```

2. Enable no-sudo operation (udev rule + capabilities on `ledcat` — see
   [Enable no-sudo operation](#enable-no-sudo-operation)).

3. Clone this repo and create your config:

   ```bash
   cp config/global.json.example config/global.json
   cp config/display.json.example config/display.json
   # edit config/global.json: ha_url, ha_token, led_matrix_driver_root
   ```

4. Install and run from the directory containing `config/`:

   ```bash
   pip install .             # or: pip install -e . (development)
   cd /path/to/directory-with-config   # the repo root in a checkout
   led-matrix-ha-display     # or: python3 -m led_matrix_ha_display
   ```

Details, hardware requirements, and the full configuration reference are
below (config options live in [docs/configuration.md](docs/configuration.md)).

## Installation / prerequisites

### Hardware

Supported and tested hardware:

- Raspberry Pi 3 Model B
- Joy-It LED-Matrix01 (64×64 RGB, Hub75)
- Joy-It RB-MatrixCtrl controller
- Separate 5 V power supply for the panel

This project targets this exact host and panel. The display is fixed at 64×64
and the driver invocation assumes the wiring above; it will not run on other
hardware or panel sizes without adaptation.

### Software

- Python 3.11 or newer — standard library only, no pip dependencies required
  to run from a clone or an installed package.
- A built [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)
  checkout — a hard dependency providing the `ledcat` binary and BDF fonts.
- The Python package bundles the alert symbol PPM assets; a non-editable
  `pip install .` does not need the source checkout at runtime.

### Build the driver

```bash
git clone https://github.com/hzeller/rpi-rgb-led-matrix.git
cd rpi-rgb-led-matrix
make
```

`make` builds the library and the examples, including
`examples-api-use/ledcat`; the BDF fonts ship in `fonts/`. Note the path of the
checkout — it is the value for `led_matrix_driver_root` in
`config/global.json`.

### Enable no-sudo operation

The driver needs access to `/dev/mem` (PWM/clock registers) and realtime thread
priority. Run the following once as root to allow the normal user to drive the
matrix without `sudo`.

1. Make `/dev/mem` group-writable for the `gpio` group:

   ```bash
   sudo tee /etc/udev/rules.d/99-rgb-led-matrix.rules > /dev/null <<'EOF'
   # Allow gpio group read/write access to /dev/mem for the RGB LED matrix.
   KERNEL=="mem", MODE="0660", GROUP="gpio"
   EOF
   sudo udevadm control --reload-rules
   sudo udevadm trigger --action=change
   sudo udevadm settle
   ```

   Verify with `ls -l /dev/mem` (`crw-rw---- ... root gpio`). Make sure your
   user is in the `gpio` group (add it with `sudo usermod -aG gpio "$USER"`
   and log out/in if needed).

2. Grant the required capabilities to the `ledcat` binary (use one `setcap`
   call — `=` replaces the capability set):

   ```bash
   printf 'cap_sys_rawio=ep\ncap_sys_nice=ep\n' \
     | sudo setcap - rpi-rgb-led-matrix/examples-api-use/ledcat
   getcap rpi-rgb-led-matrix/examples-api-use/ledcat
   # → ... cap_sys_rawio,cap_sys_nice=ep
   ```

   Re-apply the capabilities if you rebuild the driver. Note that making
   `/dev/mem` group-writable is a deliberate trade-off suitable for a
   single-user appliance; it grants raw physical-memory access to the `gpio`
   group.

### Configure

Configuration is read from `config/global.json` and `config/display.json`
under the **current working directory**, so start `led-matrix-ha-display`
from the directory that contains `config/` (the repository root in a clone, or
any runtime directory with a `config/` directory). There is no environment
variable or CLI option to change the config directory.

Copy the committed templates and edit them:

```bash
cp config/global.json.example config/global.json
cp config/display.json.example config/display.json
```

To run from a different directory, copy the two `config/*.json` files into
`config/` there (or copy the `.example` templates from the repository) and
start the command from that directory.

In `config/global.json` set at least:

- `ha_url` — your Home Assistant URL,
- `ha_token` — a Home Assistant long-lived access token,
- `led_matrix_driver_root` — the absolute path to your built
  hzeller/rpi-rgb-led-matrix checkout (the directory containing
  `examples-api-use/ledcat` and `fonts/`).

There is no default driver path and no environment variable — the field is
mandatory and validated at startup.

Create the token in Home Assistant under **Profile → Security → Long-Lived
Access Tokens** (older versions: **Profile → Long-Lived Access Tokens**). The
token lives only in `config/global.json`, which is gitignored. Both
`config/global.json` and `config/display.json` are gitignored; only the
`.example` templates are committed.

All configuration options — segments, widget types, validation rules — are
documented in [docs/configuration.md](docs/configuration.md).

### First run

```bash
pip install .
cd /path/to/directory-with-config   # contains config/global.json and config/display.json
led-matrix-ha-display
```

`pip install .` installs the `led-matrix-ha-display` console script, the
packaged symbol assets and the module used by
`python3 -m led_matrix_ha_display`. The install is self-contained; the
current working directory only supplies `config/`.

## Configuration

See [docs/configuration.md](docs/configuration.md). Alert symbol files and
their format are documented in [symbols/README.md](symbols/README.md).

## Usage

```bash
# from the directory containing config/
led-matrix-ha-display            # run until Ctrl-C (or SIGTERM)
timeout --preserve-status -s INT 8 led-matrix-ha-display   # live test
python3 tests/run_all.py         # run the test suite (no pytest needed)
```

Fetching runs in a background thread at a fixed `update_interval`
cadence; the render loop never waits on Home Assistant. A frame is
pushed at 20 fps while a scrolling value text animates, otherwise only
when new data arrives. Press Ctrl-C to exit; the matrix clears on exit
(ledcat clears the canvas on stdin EOF).

Runtime failures never kill the program:

- ❌ red cross — HA unreachable / HTTP error (connection, timeout, 5xx, 401/403)
- ❓ white question mark — HA answered, but the value is unusable
  (entity missing, `unavailable`/`unknown`, non-numeric)

Fetch errors get a grace window (`stale_after`, default 120 s): instead
of swapping to ❌ immediately, the widget keeps showing its last good
frame scaled by `stale_brightness` (default 128 ≈ 50 %) for as long as
the data is younger than `stale_after`. Once the age passes the window
the ❌ sprite takes over and exactly one warning is logged per outage
(`segment "…" (entity): stale value expired after 120s — showing
error`). `stale_after: 0` restores the immediate ❌ behaviour.

For `statistics` the same sprites apply to the whole chart: ❌ when the
history request fails, ❓ when it succeeds but no configured entity has
data in the window. If only some entities have data, the rest are drawn
and the missing ones are logged once per outage — one broken entity
never blanks the whole chart.

## Tests

```bash
python3 tests/run_all.py          # all suites, plain asserts, no dependencies
python3 tests/test_validation.py  # or one file at a time
```

The suite covers config loading, validation messages, segment geometry and
outlines, text/font rendering, the ticker, the simplebar widget (golden
frames proven byte-identical to the milestone 1 renderer), the slideshow
widget (slots, child fan-out, container plumbing), the statistics widget
(history parsing, time-weighted bucketing, gap handling, legend/gridline
geometry, failure states), the stale-while-error grace (validation of
`stale_after` and `stale_brightness`, dimmed grace frames, expiry,
statistics grace), the compositor, the data store (Entry, ABC,
in-memory implementation), the background fetcher (plan building, batch
execution, cadence) and the render-loop sync (equality gating, leaf
routing).

## Network and access notes

- Home Assistant is accessed through its REST API only; no MCP or SSH access
  is used.
- Home Assistant's authentication is not modified: the app uses a long-lived
  access token from `config/global.json`.
- The display has no authentication and is intended for a trusted local
  network only.

## Contributing, security, and changelog

- [Contributing](CONTRIBUTING.md) — how to report bugs, propose changes, and
  submit pull requests.
- [Security policy](SECURITY.md) — how to report vulnerabilities privately and
  the project's trust boundary.
- [Changelog](CHANGELOG.md) — release history.

## License

[MIT](LICENSE) — Copyright (c) 2026 Werner

Third-party assets and their licences are listed in [SBOM.md](SBOM.md).
