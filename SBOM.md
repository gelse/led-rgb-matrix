# Software Bill of Materials (SBOM)

**Project**: `led-matrix-ha-display` — Home Assistant data on a 64×64 RGB LED
matrix  
**Version**: 0.1.0  
**Maintained**: hand-maintained (no generator script) — review when
dependencies, external components or symbol provenance change; see
[`CONTRIBUTING.md`](CONTRIBUTING.md)  
**Package Manager**: none (Python standard library only)  
**Runtime**: Python 3.11+ and the built `third_party/rpi-rgb-led-matrix`
submodule ([gelse/rpi-rgb-led-matrix](https://github.com/gelse/rpi-rgb-led-matrix),
a fork of [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix))

---

## 1. Project Overview

`led-matrix-ha-display` fetches Home Assistant sensor data over the REST API,
renders configurable widgets into a 64×64 RGB frame, and streams that frame to
`ledcat` from `rpi-rgb-led-matrix`.

### 1.1 Architecture Summary

```
Home Assistant REST API
        │  (background fetch thread)
        ▼
Data store → widgets (simplebar, text, slideshow, statistics, alert)
        │
        ▼
64×64 RGB frame → ledcat (rpi-rgb-led-matrix) → Joy-It LED-Matrix01 panel
```

Symbol assets are generated ahead of time from SVG sources into PPM P6 files
and read directly by the `alert` widget. ImageMagick is never needed at
runtime.

---

## 2. Runtime Dependencies

### 2.1 Direct Runtime Dependencies

No Python package dependencies. The project uses only the Python 3.11+
standard library.

### 2.2 Runtime Components and Third-Party Code

| Component | Version / source | License | Purpose |
| --------- | ---------------- | ------- | ------- |
| [gelse/rpi-rgb-led-matrix](https://github.com/gelse/rpi-rgb-led-matrix) (fork of [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)) | Git submodule at `third_party/rpi-rgb-led-matrix`, pinned commit; built locally with `make` | GPL-2.0 (source headers name version 2; upstream README grants "or any later version") | Provides `ledcat` and BDF fonts; included via the submodule, not copied into the Python package |
| Python | 3.11 or newer | PSF-2.0 | Runtime interpreter |

---

## 3. Build and Generation Dependencies

These are needed only for development or regenerating symbols, not to run the
matrix.

| Tool / package | Version | License | Purpose |
| -------------- | ------- | ------- | ------- |
| Python | 3.11+ | PSF-2.0 | Running `tools/generate_symbols.py` and the test suite |
| [ImageMagick 7](https://imagemagick.org/) (`magick`) | 7.x (any release; not pinned) | ImageMagick License (Apache-2.0 compatible) | Rasterising `symbols/*.svg` into PPM P6 files; not redistributed |

---

## 4. Third-Party Assets

### 4.1 Symbol artwork

The symbol SVGs in `symbols/` are based on the
[apancik/public-domain-icons](https://github.com/apancik/public-domain-icons)
collection, pinned to commit
[`df284bf4bbd52becf5d3cf73791660e3f538a1e3`](https://github.com/apancik/public-domain-icons/tree/df284bf4bbd52becf5d3cf73791660e3f538a1e3).
The upstream collection is released free of copyright restrictions (CC0 /
public domain), usable and modifiable without attribution; the project records
it as **CC0-1.0**.

- **36 SVGs** originate from `public-domain-icons`; 13 were modified and
  coloured locally for the black LED matrix.
- **1 SVG** (`battery_low.svg`) is self-authored by Werner Schiller.
- All local SVGs and the generated PPM files are recorded per symbol in
  [`symbols/manifest.json`](symbols/manifest.json) with upstream file URL,
  author, licence (`CC0-1.0`) and modification status.
- Source URL:
  https://github.com/apancik/public-domain-icons
- Generated PPMs live under the packaged runtime directory
  `src/led_matrix_ha_display/symbols/<name>/{16x16,24x24,32x32,64x64}.ppm`
  and inherit their source SVG's licence.

| Local symbol | Upstream file | Source | Local status |
| ------------ | ------------- | ------ | ------------ |
| `alert` | `symbol bang exclamation point punctuation.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20bang%20exclamation%20point%20punctuation.svg) | unmodified |
| `alert2` | `symbol alert.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20alert.svg) | unmodified |
| `battery_low` | self-authored | — | — |
| `check` | `symbol check tick checkmark punctuation correct grade.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20check%20tick%20checkmark%20punctuation%20correct%20grade.svg) | unmodified |
| `cloud` | `symbol cloud weather butt rain.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20cloud%20weather%20butt%20rain.svg) | modified + coloured locally |
| `contrast` | `symbol toggle adjust.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20toggle%20adjust.svg) | unmodified |
| `delete` | `symbol cross delete remove multiply.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20cross%20delete%20remove%20multiply.svg) | modified + coloured locally |
| `denied` | `symbol denied restricted private no entry.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20denied%20restricted%20private%20no%20entry.svg) | modified + coloured locally |
| `drop` | `symbol drop.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20drop.svg) | modified + coloured locally |
| `exit` | `symbol exit leave emergency.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20exit%20leave%20emergency.svg) | unmodified |
| `eye` | `symbol eye pupil big brother surveillance.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20eye%20pupil%20big%20brother%20surveillance.svg) | modified + coloured locally |
| `fire` | `symbol fire.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20fire.svg) | modified + coloured locally |
| `gear` | `symbol gear settings preferences.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20gear%20settings%20preferences.svg) | unmodified |
| `glasswater` | `object drinking water.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20drinking%20water.svg) | modified + coloured locally |
| `heart` | `symbol heart love like save.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20heart%20love%20like%20save.svg) | modified + coloured locally |
| `lightning` | `symbol bolt lightning.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20bolt%20lightning.svg) | modified + coloured locally |
| `lock` | `object lock secure private safe.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20lock%20secure%20private%20safe.svg) | unmodified |
| `mail` | `object envelope letter mail stamp send inbox message white.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20envelope%20letter%20mail%20stamp%20send%20inbox%20message%20white.svg) | unmodified |
| `moon` | `symbol moon weather shine brightness.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20moon%20weather%20shine%20brightness.svg) | unmodified |
| `music` | `symbol note music crotchet quaver quarter note.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20note%20music%20crotchet%20quaver%20quarter%20note.svg) | unmodified |
| `no` | `symbol no.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20no.svg) | unmodified |
| `noentry` | `symbol no entry do not enter.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20no%20entry%20do%20not%20enter.svg) | modified + coloured locally |
| `onoff` | `symbol power on off.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20power%20on%20off.svg) | unmodified |
| `phone` | `object phone telephone landline.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20phone%20telephone%20landline.svg) | unmodified |
| `play` | `symbol play.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20play.svg) | unmodified |
| `plus` | `symbol plus add addition maths operators.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20plus%20add%20addition%20maths%20operators.svg) | unmodified |
| `question` | `symbol information question help.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20information%20question%20help.svg) | unmodified |
| `recycle` | `symbol recycling.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20recycling.svg) | modified + coloured locally |
| `repeat` | `symbol reload reload refresh.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20reload%20reload%20refresh.svg) | unmodified |
| `snowflake` | `object snowflake snowflake.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20snowflake%20snowflake.svg) | unmodified |
| `square` | `symbol square shape geometry stop.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20square%20shape%20geometry%20stop.svg) | unmodified |
| `star` | `symbol star star like save favourite.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20star%20star%20like%20save%20favourite.svg) | unmodified |
| `sun` | `object sun weather shine brightness.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20sun%20weather%20shine%20brightness.svg) | modified + coloured locally |
| `trash` | `object rubbish trash can waste bin empty.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20rubbish%20trash%20can%20waste%20bin%20empty.svg) | unmodified |
| `triangle` | `symbol triangle empty.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20triangle%20empty.svg) | unmodified |
| `unlock` | `object lock secure private safe unlocked.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/object%20lock%20secure%20private%20safe%20unlocked.svg) | unmodified |
| `zap` | `symbol zap.svg` | [df284bf4bbd5](https://github.com/apancik/public-domain-icons/blob/df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/symbol%20zap.svg) | modified + coloured locally |

### 4.2 Fonts

BDF fonts are supplied by the `third_party/rpi-rgb-led-matrix` submodule (a fork
of `hzeller/rpi-rgb-led-matrix`) and are not copied into this repository's
Python package.

---

## 5. License Summary

| Component | License |
| --------- | ------- |
| Project source code | GPL-2.0-only (Copyright (C) 2026 Werner Schiller) |
| `third_party/rpi-rgb-led-matrix` submodule (gelse fork of hzeller/rpi-rgb-led-matrix) | GPL-2.0 (upstream copyright and notices retained; upstream README grants "or any later version") |
| Symbol SVGs and generated PPMs | CC0-1.0 |
| Runtime Python standard library | PSF-2.0 |

The project source code is distributed under GPL-2.0-only. The driver
submodule is distributed under GPL-2.0: its source headers name version 2 and
the upstream README permits version 2.0 or any later version
(GPL-2.0-or-later). Symbol assets are CC0-1.0, and the Python standard library
is PSF-2.0. See [`LICENSE`](LICENSE) for the project licence and the
submodule's `COPYING` file for upstream driver notices.

---

## 6. Verification

- `python3 tools/generate_symbols.py` regenerates all 37 symbols × 4
  resolutions (148 PPM P6 files) from `symbols/*.svg`.
- `python3 tests/run_all.py` verifies configuration handling, symbol
  validation, widgets and rendering, including the driver fork update script
  against local git repositories.
- `python3 tools/update_driver_fork.py --dry-run` checks the fork and submodule
  sync without modifying anything.
- `make -C third_party/rpi-rgb-led-matrix` builds the driver from the pinned
  submodule.
- `symbols/manifest.json` is the per-symbol source of truth for descriptions,
  sizes and provenance.
- `SBOM.md` is hand-maintained (there is no generator script); review it when
  dependencies, external components or symbol provenance change.
