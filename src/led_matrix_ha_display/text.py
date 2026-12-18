"""BDF font loading, value formatting, and failure sprites.

Text is rendered to mono bitmaps (one int bit-mask per row) which callers
blit with compositor.blit_mono. The font comes from the driver project's
fonts/ directory — no third-party dependencies.

Sprites: the two failure symbols from the design — a red cross (fetch
failed) and a white question mark (value unusable) — are mono bitmaps too;
the caller chooses the colour.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import DRIVER_SUBMODULE_PATH

_FALLBACK_CHAR = ord("?")

# Configured at startup from the driver submodule path. Widgets load the
# font via load_font(), which uses this path.
_configured_font_path: Path | None = None


def font_path_for_driver_root(
    driver_root: str | Path = DRIVER_SUBMODULE_PATH,
) -> Path:
    """BDF font path inside the driver submodule checkout.

    Defaults to the fixed relative submodule path
    ``third_party/rpi-rgb-led-matrix`` under the current working directory.
    """
    return Path(driver_root) / "fonts" / "5x7.bdf"


def configure_font(driver_root: str | Path = DRIVER_SUBMODULE_PATH) -> Path:
    """Set the font location from the driver root.

    Must be called once at startup (before load_font()). Defaults to the
    relative submodule path. Returns the resolved font path.
    """
    global _configured_font_path, _font
    _configured_font_path = font_path_for_driver_root(driver_root)
    _font = None  # reset cache so a new config takes effect
    return _configured_font_path


@dataclass(frozen=True)
class MonoBitmap:
    """A mono image: rows[i] is a bit-mask, bit dx set = pixel at (dx, i)."""

    w: int
    h: int
    rows: tuple[int, ...]


@dataclass(frozen=True)
class _Glyph:
    dwidth: int
    bbx: tuple[int, int, int, int]  # w, h, xoff, yoff (yoff = bottom vs baseline)
    rows: tuple[int, ...]


class BdfFont:
    """Minimal BDF font parser (enough for fixed-width Latin text)."""

    def __init__(self, path: Path) -> None:
        path = Path(path)
        if not path.exists():
            raise RuntimeError(
                f"font file not found: {path} — the "
                f"{DRIVER_SUBMODULE_PATH} driver submodule provides the "
                "BDF fonts; initialise and build it with: "
                "git submodule update --init --recursive && "
                f"make -C {DRIVER_SUBMODULE_PATH}"
            )
        self.path = path
        self.glyphs: dict[int, _Glyph] = {}
        self.bbox_h = 7
        self.baseline = 6
        self._parse(path.read_text(encoding="latin-1"))

    def _parse(self, text: str) -> None:
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.startswith("FONTBOUNDINGBOX"):
                _, _fw, fh, _fx, fy = line.split()
                self.bbox_h = int(fh)
                # fy is the offset of the bottom below the baseline (<= 0).
                self.baseline = int(fh) + int(fy)
            elif line.startswith("STARTCHAR"):
                glyph, i = self._parse_glyph(lines, i)
                if glyph is not None:
                    encoding, g = glyph
                    self.glyphs[encoding] = g
                continue
            i += 1

    @staticmethod
    def _parse_glyph(lines: list[str], start: int):
        encoding = None
        dwidth = None
        bbx = None
        bitmap: list[str] = []
        in_bitmap = False
        i = start + 1
        while i < len(lines):
            line = lines[i]
            if line.startswith("ENCODING"):
                encoding = int(line.split()[1])
            elif line.startswith("DWIDTH"):
                dwidth = int(line.split()[1])
            elif line.startswith("BBX"):
                parts = line.split()
                bbx = tuple(int(p) for p in parts[1:5])
            elif line.startswith("BITMAP"):
                in_bitmap = True
            elif line.startswith("ENDCHAR"):
                break
            elif in_bitmap and line.strip():
                bitmap.append(line.strip())
            i += 1
        if encoding is None or encoding < 0 or bbx is None:
            return None, i + 1
        w, h, xoff, yoff = bbx
        rows: list[int] = []
        for row_hex in bitmap[:h]:
            # Hex rows are MSB-first, padded to whole bytes; keep the w
            # leftmost bits (bit w-1-x -> our bit x).
            bits = 0
            for x in range(w):
                byte_i = x // 8
                if byte_i * 2 + 1 >= len(row_hex):
                    break  # row data exhausted -> remaining bits are 0
                byte_val = int(row_hex[byte_i * 2:byte_i * 2 + 2], 16)
                if (byte_val >> (7 - (x % 8))) & 1:
                    bits |= 1 << x
            rows.append(bits)
        while len(rows) < h:
            rows.append(0)
        advance = dwidth if dwidth is not None else w + 1
        return (encoding, _Glyph(advance, (w, h, xoff, yoff), tuple(rows))), i + 1

    def render_line(self, text: str) -> MonoBitmap:
        """Render text into a mono bitmap at the font's natural size."""
        pen = 0
        placements: list[tuple[int, _Glyph]] = []
        for ch in text:
            glyph = self.glyphs.get(ord(ch))
            if glyph is None:
                glyph = self.glyphs.get(_FALLBACK_CHAR)
            if glyph is None:
                continue
            placements.append((pen, glyph))
            pen += glyph.dwidth
        rows = [0] * self.bbox_h
        for pen_x, glyph in placements:
            gw, gh, xoff, yoff = glyph.bbx
            top = self.baseline - (yoff + gh)
            for gy in range(gh):
                yy = top + gy
                if 0 <= yy < self.bbox_h and gy < len(glyph.rows):
                    rows[yy] |= glyph.rows[gy] << max(0, pen_x + xoff)
        return MonoBitmap(max(pen, 1), self.bbox_h, tuple(rows))


# ---------------------------------------------------------------------------
# Font cache
# ---------------------------------------------------------------------------

_font: BdfFont | None = None


def load_font() -> BdfFont:
    """Load and cache the BDF font (raises RuntimeError if missing).

    Requires configure_font() to have been called at startup.
    """
    global _font
    if _font is None:
        if _configured_font_path is None:
            raise RuntimeError(
                "font is not configured — call configure_font() at startup "
                f"(driver submodule {DRIVER_SUBMODULE_PATH})"
            )
        _font = BdfFont(_configured_font_path)
    return _font


# ---------------------------------------------------------------------------
# Value formatting
# ---------------------------------------------------------------------------


def format_value(value: float, unit: str | None) -> str:
    """Format a sensor value with at most one decimal, no trailing .0.

    73.0 -> "73", 12.4 -> "12.4", 5.0 -> "5"; the unit is appended as-is.
    """
    text = f"{value:.1f}"
    if text.endswith(".0"):
        text = text[:-2]
    return text + (unit or "")


# ---------------------------------------------------------------------------
# Bitmap scaling
# ---------------------------------------------------------------------------


def scale_bitmap(bmp: MonoBitmap, target_w: int, target_h: int) -> MonoBitmap:
    """Nearest-neighbor scale to exactly target_w x target_h (>=1)."""
    target_w = max(1, target_w)
    target_h = max(1, target_h)
    rows: list[int] = []
    for ty in range(target_h):
        sy = min(bmp.h - 1, ty * bmp.h // target_h)
        src = bmp.rows[sy]
        mask = 0
        for tx in range(target_w):
            sx = min(bmp.w - 1, tx * bmp.w // target_w)
            if (src >> sx) & 1:
                mask |= 1 << tx
        rows.append(mask)
    return MonoBitmap(target_w, target_h, tuple(rows))


def fit_bitmap(bmp: MonoBitmap, box_w: int, box_h: int) -> MonoBitmap:
    """Scale a bitmap to fit a box: integer upscale when it fits, else down."""
    if bmp.w <= box_w and bmp.h <= box_h:
        k = max(1, min(box_w // bmp.w, box_h // bmp.h))
        if k > 1:
            return scale_bitmap(bmp, bmp.w * k, bmp.h * k)
        return bmp
    k = min(box_w / bmp.w, box_h / bmp.h)
    return scale_bitmap(bmp, max(1, round(bmp.w * k)), max(1, round(bmp.h * k)))


# ---------------------------------------------------------------------------
# Failure sprites
# ---------------------------------------------------------------------------


def error_sprite(box_w: int, box_h: int) -> MonoBitmap | None:
    """A cross (fetch failed) scaled to fill a box, or None if impossible."""
    n = min(box_w, box_h)
    if n < 2:
        return None
    thickness = n // 16 if n >= 16 else (1 if n >= 9 else 0)
    rows: list[int] = []
    for y in range(n):
        mask = 0
        for x in range(n):
            if abs(x - y) <= thickness or abs(x + y - (n - 1)) <= thickness:
                mask |= 1 << x
        rows.append(mask)
    return MonoBitmap(n, n, tuple(rows))


def unknown_sprite(font: BdfFont, box_w: int, box_h: int) -> MonoBitmap | None:
    """A '?' glyph fitted to a box, or None if the box is too small."""
    n = min(box_w, box_h)
    if n < 2:
        return None
    glyph = font.glyphs.get(ord("?"))
    if glyph is None:
        return error_sprite(box_w, box_h)
    gw, gh, _, _ = glyph.bbx
    bmp = MonoBitmap(gw, gh, glyph.rows)
    return fit_bitmap(bmp, n, n)
