#!/usr/bin/env python3
"""Generate symbol PPM files from the SVG sources in ``symbols/``.

For every ``symbols/<name>.svg`` this creates the packaged runtime directory
``src/led_matrix_ha_display/symbols/<name>/`` and writes 16x16, 24x24, 32x32
and 64x64 PPM P6 files.

ImageMagick 7 (``magick``) is required only for this generation step.  The
running matrix reads the committed PPM files directly and never invokes
ImageMagick.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE_SYMBOLS_DIR = REPO_ROOT / "symbols"
SYMBOLS_DIR = REPO_ROOT / "src" / "led_matrix_ha_display" / "symbols"
RESOLUTIONS = ((16, 16), (24, 24), (32, 32), (64, 64))
RENDER_SIZE = 512

# Achromatic fills/strokes at or below this brightness are treated as white
# so monochrome icons stay visible on the black LED matrix.
DARK_MAX_CHANNEL = 48
DARK_MAX_DELTA = 16

_ROOT_TAG_RE = re.compile(r"<svg\b[^>]*>", re.DOTALL)
_COLOUR_ATTR_RE = re.compile(r'(?P<attr>\b(?:fill|stroke))="(?P<value>[^"]*)"')
_RGB_RE = re.compile(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", re.I)


def require_magick() -> str:
    """Return the ImageMagick 7 executable path or exit with a clear error."""
    exe = shutil.which("magick")
    message = (
        "error: ImageMagick 7 (`magick`) is required to generate symbol "
        "PPMs, but it was not found on PATH.\n"
        "Install ImageMagick 7 and retry. The running matrix does not need "
        "ImageMagick — it reads the committed PPM files directly."
    )
    if exe is None:
        sys.exit(message)
    try:
        check = subprocess.run(
            [exe, "-version"], capture_output=True, text=True, check=False
        )
    except OSError as exc:
        sys.exit(f"{message}\n({exc})")
    if check.returncode != 0:
        sys.exit(f"{message}\n({check.stderr.strip() or 'magick -version failed'})")
    return exe


def _parse_colour(value: str) -> tuple[int, int, int] | None:
    text = value.strip().lower()
    if text == "black":
        return (0, 0, 0)
    if text.startswith("#"):
        digits = text[1:]
        if len(digits) == 3:
            digits = "".join(ch * 2 for ch in digits)
        if len(digits) in (6, 8):
            try:
                return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                return None
    match = _RGB_RE.fullmatch(text)
    if match:
        return tuple(int(part) for part in match.groups())  # type: ignore[return-value]
    return None


def _is_dark_achromatic(value: str) -> bool:
    colour = _parse_colour(value)
    if colour is None:
        return False
    return (max(colour) <= DARK_MAX_CHANNEL
            and max(colour) - min(colour) <= DARK_MAX_DELTA)


def _replace_colour_attr(match: re.Match[str]) -> str:
    if _is_dark_achromatic(match.group("value")):
        return f'{match.group("attr")}="#ffffff"'
    return match.group(0)


def preprocess_svg(text: str) -> str:
    """Prepare an SVG for rendering to a square PPM.

    The SVG gets a fixed square canvas, uncoloured paths inherit white, and
    dark achromatic fills/strokes become white.  Explicit chromatic colours
    are preserved.
    """
    def prepare_root(match: re.Match[str]) -> str:
        tag = match.group(0)
        tag = re.sub(r'\s+(?:width|height)="[^"]*"', "", tag)
        closing = "/>" if tag.endswith("/>") else ">"
        body = tag[:-len(closing)].rstrip()
        if not re.search(r'\sfill="', body):
            body += ' fill="#ffffff"'
        body += f' width="{RENDER_SIZE}" height="{RENDER_SIZE}"'
        return body + closing

    text = _ROOT_TAG_RE.sub(prepare_root, text, count=1)
    return _COLOUR_ATTR_RE.sub(_replace_colour_attr, text)


def _run_magick(magick: str, svg_path: Path, tmp_svg: Path,
                width: int, height: int) -> bytes:
    tmp_svg.write_text(
        preprocess_svg(svg_path.read_text(encoding="utf-8")), encoding="utf-8"
    )
    proc = subprocess.run(
        [
            magick,
            "-background", "black",
            str(tmp_svg),
            "-alpha", "remove",
            "-alpha", "off",
            "-resize", f"{width}x{height}!",
            "-depth", "8",
            "ppm:-",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or f"magick exited with {proc.returncode}")
    data = proc.stdout
    header = f"P6\n{width} {height}\n255\n".encode("ascii")
    expected = len(header) + width * height * 3
    if not data.startswith(header) or len(data) != expected:
        raise RuntimeError(
            f"unexpected PPM output for {width}x{height} "
            f"(header ok: {data.startswith(header)}, {len(data)} bytes, "
            f"expected {expected})"
        )
    return data


def main() -> int:
    magick = require_magick()
    svgs = sorted(SOURCE_SYMBOLS_DIR.glob("*.svg"))
    if not svgs:
        sys.exit(f"error: no SVG files found in {SOURCE_SYMBOLS_DIR}")

    generated = 0
    for svg_path in svgs:
        out_dir = SYMBOLS_DIR / svg_path.stem
        out_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="led-symbol-") as tmp:
            tmp_svg = Path(tmp) / "source.svg"
            for width, height in RESOLUTIONS:
                try:
                    data = _run_magick(
                        magick, svg_path, tmp_svg, width, height
                    )
                except RuntimeError as exc:
                    print(
                        f"error: failed to render {svg_path.name} at "
                        f"{width}x{height}: {exc}",
                        file=sys.stderr,
                    )
                    return 1
                out_path = out_dir / f"{width}x{height}.ppm"
                tmp_out = out_path.with_name(out_path.name + ".tmp")
                tmp_out.write_bytes(data)
                tmp_out.replace(out_path)
                generated += 1
        print(f"{svg_path.stem}: " + ", ".join(
            f"{w}x{h}" for w, h in RESOLUTIONS
        ))
    print(
        f"generated {len(svgs)} symbols, {generated} PPM files in "
        f"{SYMBOLS_DIR.relative_to(REPO_ROOT)}/"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
