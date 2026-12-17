"""Tests for text rendering: value formatting, BDF font, scaling, sprites."""

import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))

from led_matrix_ha_display.config import load_global_config  # noqa: E402
from led_matrix_ha_display.text import (  # noqa: E402
    BdfFont,
    MonoBitmap,
    configure_font,
    error_sprite,
    fit_bitmap,
    format_value,
    load_font,
    scale_bitmap,
    unknown_sprite,
)
from led_matrix_ha_display.validation import validate  # noqa: E402


def _driver_root() -> str:
    raw = load_global_config(PROJECT / "config" / "global.json")
    settings, _, _, problems = validate(raw, {"segments": [], "widgets": []})
    if problems or settings is None:
        root = raw.get("led_matrix_driver_root")
        if isinstance(root, str) and root.strip():
            return root
        raise RuntimeError("led_matrix_driver_root not configured in config/global.json")
    return settings.led_matrix_driver_root


# Configure font from the real project config (no hardcoded path).
configure_font(_driver_root())


# ---------------------------------------------------------------------------
# format_value
# ---------------------------------------------------------------------------


def test_format_value_drops_trailing_zero():
    assert format_value(73.0, "%") == "73%"
    assert format_value(5.0, None) == "5"


def test_format_value_keeps_one_decimal():
    assert format_value(12.4, "°C") == "12.4°C"
    assert format_value(-3.2, "V") == "-3.2V"


def test_format_value_rounds_to_one_decimal():
    assert format_value(12.45, None) == "12.4" or format_value(12.45, None) == "12.5"
    assert format_value(1234.56, "W") == "1234.6W"


def test_format_value_no_unit():
    assert format_value(42, "") == "42"


# ---------------------------------------------------------------------------
# Font loading and line rendering
# ---------------------------------------------------------------------------


def test_font_loads():
    font = load_font()
    assert font.bbox_h >= 5
    assert len(font.glyphs) > 100
    assert ord("7") in font.glyphs


def test_render_line_has_ink():
    font = load_font()
    bmp = font.render_line("73%")
    assert bmp.h == font.bbox_h
    assert bmp.w > 0
    assert any(row for row in bmp.rows)  # something drawn


def test_render_line_width_grows_with_text():
    font = load_font()
    short = font.render_line("7")
    long = font.render_line("73.5%")
    assert long.w > short.w


def test_render_line_unknown_char_falls_back():
    font = load_font()
    bmp = font.render_line("7é")  # é not in the fixed font? fallback drawn
    assert bmp.w > 0


def test_font_missing_file_raises():
    try:
        BdfFont(Path("/nonexistent/font.bdf"))
        raise AssertionError("expected RuntimeError")
    except RuntimeError as exc:
        message = str(exc)
        assert "font file not found" in message
        assert "led_matrix_driver_root" in message


# ---------------------------------------------------------------------------
# Scaling
# ---------------------------------------------------------------------------


def test_scale_bitmap_down():
    font = load_font()
    bmp = font.render_line("73%")
    scaled = scale_bitmap(bmp, max(1, bmp.w * 3 // bmp.h), 3)
    assert scaled.h == 3
    assert scaled.w >= 1
    assert any(scaled.rows)


def test_scale_bitmap_upstretches():
    bmp = MonoBitmap(2, 2, (0b10, 0b01))
    scaled = scale_bitmap(bmp, 4, 4)
    assert scaled.w == 4 and scaled.h == 4
    # Nearest neighbor: top-left quadrant mirrors the source top-left pixel
    assert (scaled.rows[0] >> 3) & 1 == 1   # top-right pixel = src top-right
    assert scaled.rows[0] & 1 == 0


def test_fit_bitmap_upscales_within_box():
    font = load_font()
    bmp = font.render_line("?")
    fitted = fit_bitmap(bmp, 64, 64)
    assert fitted.w <= 64 and fitted.h <= 64
    assert fitted.h > bmp.h  # actually grew
    assert any(fitted.rows)


def test_fit_bitmap_downscales_to_box():
    bmp = MonoBitmap(50, 50, tuple(1 << 49 for _ in range(50)))
    fitted = fit_bitmap(bmp, 10, 10)
    assert fitted.w <= 10 and fitted.h <= 10


# ---------------------------------------------------------------------------
# Failure sprites
# ---------------------------------------------------------------------------


def test_error_sprite_shape():
    sprite = error_sprite(64, 64)
    assert sprite is not None
    assert sprite.w == 64 and sprite.h == 64
    ink = [i for i, row in enumerate(sprite.rows) if row]
    assert ink  # drawn
    # Corner pixels are part of the X
    assert sprite.rows[0] & 1
    assert sprite.rows[63] & 1
    # Vertical symmetry: row i mirrors row n-1-i
    for i in range(32):
        assert sprite.rows[i] == sprite.rows[63 - i]


def test_error_sprite_too_small_returns_none():
    assert error_sprite(1, 1) is None
    assert error_sprite(0, 10) is None


def test_error_sprite_small_size():
    sprite = error_sprite(5, 5)
    assert sprite is not None and sprite.w == 5 and sprite.h == 5
    assert any(sprite.rows)


def test_unknown_sprite_fits_box():
    font = load_font()
    sprite = unknown_sprite(font, 20, 20)
    assert sprite is not None
    assert sprite.w <= 20 and sprite.h <= 20
    assert any(sprite.rows)


def test_unknown_sprite_too_small_returns_none():
    font = load_font()
    assert unknown_sprite(font, 1, 2) is None


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
