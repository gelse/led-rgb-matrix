# Symbols

Symbol images for the `alert` widget. Each symbol has a source SVG at
`symbols/<name>.svg` and a packaged runtime directory
`src/led_matrix_ha_display/symbols/<name>/` holding one PPM file per
resolution. An alert config references the symbol by name, e.g.
`"symbol": "battery_low"`; the older `"battery_low.ppm"` form is accepted
too.

## Layout and naming

```
symbols/                                   # source SVGs and metadata (repo)
  <name>.svg
  manifest.json
  README.md

src/led_matrix_ha_display/symbols/         # packaged runtime assets
  <name>/
    <W>x<H>.ppm
```

For example `symbols/battery_low.svg` generates
`src/led_matrix_ha_display/symbols/battery_low/{16x16,24x24,32x32,64x64}.ppm`.
The PPM directories are packaged with the Python module, so a non-editable
`pip install .` includes them and resolves symbols independently of the
current working directory. The filename must be `<width>x<height>.ppm` and
match the image's real dimensions. A symbol may have any subset of
resolutions; startup requires at least one such file in the directory.
Because the filename matches the image size, the widget can pick a resolution
without opening the files first.

## Selection

The widget never scales a symbol. Instead it picks the largest available
resolution that fits its draw box:

- **Text shown** (default): the draw box is the segment width × one third of
  the segment height (the symbol sits above the text).
- **Text hidden** (`"show_text": false`): the draw box is the whole segment.

A resolution counts as fitting when both box width and box height are at
least the image size minus a small tolerance:

| Size | Tolerance |
|------|-----------|
| 8×8  | 1 px |
| 16×16 | 1 px |
| 24×24 | 1 px |
| 32×32 | 2 px |
| 64×64 | 2 px |

The largest fitting resolution is centred in the box and clipped to it. If
nothing fits, the smallest available resolution is drawn the same way.

## Format

Symbols are **PPM P6** files: a plain-text header followed by raw RGB24
pixels (8 bits per channel).

```
P6
<width> <height>
255
<red><green><blue> ...   (width * height * 3 bytes)
```

Startup rejects a file that breaks any of these rules:

- header must start with `P6`, followed by width, height and maxval;
- `maxval` must be `255`;
- payload must be at least `width * height * 3` bytes.

## Generating from SVG

The PPM files are generated from `symbols/*.svg` and committed. ImageMagick 7
(`magick`) is required **only for generating/regenerating symbols** — the
running matrix reads the PPM files directly and never invokes it.

```bash
python3 tools/generate_symbols.py
```

The script:

- checks for `magick` up front and exits non-zero with an install hint if
  it is missing;
- scans every source SVG in `symbols/*.svg`, creates
  `src/led_matrix_ha_display/symbols/<stem>/` if needed;
- renders **16×16, 24×24, 32×32 and 64×64** PPM P6 files into that packaged
  directory, overwriting existing ones on every run;
- uses a fixed 512×512 render canvas, preserving the SVG's aspect ratio and
  padding non-square art onto a black square;
- maps achromatic black/near-black fills and strokes to white so monochrome
  icons are visible on the black LED matrix, while explicit chromatic
  colours (red, orange, blue, yellow, …) are preserved;
- leaves `manifest.json` and the SBOM for you to update when adding a new
  symbol (they carry curated provenance).

If you add or change an SVG, run the script and commit the regenerated PPMs
together with the SVG.

## Provenance

Only CC0/public-domain art or self-authored icons are accepted. Every
symbol is recorded in [manifest.json](manifest.json) with its description,
available sizes, and provenance (`source`, `author`, `licence`, `modified`).

The SVG set is based on the public-domain icon collection
[apancik/public-domain-icons](https://github.com/apancik/public-domain-icons)
at commit [`df284bf4bbd52becf5d3cf73791660e3f538a1e3`](https://github.com/apancik/public-domain-icons/tree/df284bf4bbd52becf5d3cf73791660e3f538a1e3).
Several SVGs were modified and coloured locally; the manifest records the
exact upstream file URL for each symbol and marks whether the local SVG
differs from upstream. `battery_low.svg` is self-authored. The upstream
collection carries no copyright restrictions and is used under CC0-1.0.

The generated PPM files inherit the licence of their source SVG. See the
project root [SBOM.md](../SBOM.md) for the third-party asset summary.

## Adding a symbol

1. Add `symbols/<name>.svg`.
2. Run `python3 tools/generate_symbols.py` to create the four PPM files under
   `src/led_matrix_ha_display/symbols/<name>/`.
3. Add an entry for `<name>` to `symbols/manifest.json` (description,
   sizes, provenance — include the upstream URL and `modified` flag if
   based on an existing icon).
4. Mention the new asset in `SBOM.md` if it introduces new third-party
   art or provenance.
5. Point an alert's `symbol` in `config/display.json` at `<name>`
   (`"<name>.ppm"` also works).
6. Run `python3 tests/run_all.py`.

Startup validates the whole config before anything is displayed. A missing
symbol directory is reported as `symbol: "<name>" not found in symbols/`, a
directory without any `<W>x<H>.ppm` as having no resolution files, and the
program exits 1. A malformed file fails while the alert widget loads.
Runtime symbols are read from the packaged
`src/led_matrix_ha_display/symbols/` directory.

## Preshipped symbols

All symbols ship at 16×16, 24×24, 32×32 and 64×64 inside the package. See
[manifest.json](manifest.json) for descriptions and provenance.

| Name | Meaning |
|------|---------|
| `alert` | Exclamation mark alert |
| `alert2` | Warning triangle / alert |
| `battery_low` | Low battery warning |
| `check` | Checkmark / OK |
| `cloud` | Cloud / cloudy weather |
| `contrast` | Contrast / brightness adjustment |
| `delete` | Delete / remove |
| `denied` | Denied / restricted |
| `drop` | Water drop / humidity / leak |
| `exit` | Exit / leave |
| `eye` | Eye / visibility |
| `fire` | Fire alert |
| `gear` | Gear / settings |
| `glasswater` | Drinking water |
| `heart` | Heart / health / favourite |
| `lightning` | Lightning / electrical |
| `lock` | Locked / secure |
| `mail` | Mail / message |
| `moon` | Moon / night |
| `music` | Music / audio |
| `no` | No / prohibition |
| `noentry` | No entry / do not enter |
| `onoff` | Power on/off |
| `phone` | Phone / telephone |
| `play` | Play / start |
| `plus` | Plus / add |
| `question` | Question / help |
| `recycle` | Recycling |
| `repeat` | Repeat / refresh / reload |
| `snowflake` | Snowflake / freezing / cold |
| `square` | Square / stop |
| `star` | Star / favourite |
| `sun` | Sun / daylight |
| `trash` | Trash / waste |
| `triangle` | Triangle / warning outline |
| `unlock` | Unlocked / insecure |
| `zap` | Zap / lightning bolt |
