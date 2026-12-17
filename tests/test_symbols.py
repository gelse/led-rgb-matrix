"""Tests for the symbol asset layout, manifest and SVG preprocessing."""

import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SYMBOLS = PROJECT / "symbols"
PACKAGE_SYMBOLS = PROJECT / "src" / "led_matrix_ha_display" / "symbols"
REQUIRED_SIZES = ("16x16", "24x24", "32x32", "64x64")
UPSTREAM_PREFIX = ("https://github.com/apancik/public-domain-icons/blob/"
                   "df284bf4bbd52becf5d3cf73791660e3f538a1e3/dist/")


sys.path.insert(0, str(PROJECT / "src"))

from led_matrix_ha_display import validation as validation_mod  # noqa: E402
from led_matrix_ha_display.widgets import alert as alert_mod  # noqa: E402


def _load_generator():
    path = PROJECT / "tools" / "generate_symbols.py"
    spec = importlib.util.spec_from_file_location("generate_symbols", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read_ppm(path):
    data = path.read_bytes()
    match = re.match(rb"P6\n(\d+) (\d+)\n255\n", data)
    assert match is not None, f"bad PPM header in {path}"
    width, height = int(match.group(1)), int(match.group(2))
    payload = data[match.end():]
    assert len(payload) >= width * height * 3, f"short payload in {path}"
    return width, height, len(payload)


def test_every_svg_has_required_ppm_resolutions():
    svgs = sorted(SYMBOLS.glob("*.svg"))
    assert svgs, "expected SVG symbol sources"
    for svg in svgs:
        symbol_dir = PACKAGE_SYMBOLS / svg.stem
        assert symbol_dir.is_dir(), f"missing directory for {svg.name}"
        for size in REQUIRED_SIZES:
            ppm = symbol_dir / f"{size}.ppm"
            assert ppm.is_file(), f"missing {ppm}"
            width, height, payload = _read_ppm(ppm)
            expected_w, expected_h = (int(part) for part in size.split("x"))
            assert (width, height) == (expected_w, expected_h)
            assert payload == width * height * 3


def test_manifest_matches_svg_sources_and_provenance():
    manifest = json.loads((SYMBOLS / "manifest.json").read_text())
    entries = manifest["symbols"]
    svg_names = {path.stem for path in SYMBOLS.glob("*.svg")}
    assert {entry["name"] for entry in entries} == svg_names
    assert len(entries) == len(svg_names)

    for entry in entries:
        name = entry["name"]
        assert entry["description"]
        assert entry["sizes"] == list(REQUIRED_SIZES)
        provenance = entry["provenance"]
        assert isinstance(provenance["modified"], bool)
        assert provenance["author"]
        assert provenance["licence"] == "CC0-1.0"
        source = provenance["source"]
        if source != "self-authored":
            assert source.startswith(UPSTREAM_PREFIX), (name, source)


def test_no_stale_symbol_directories():
    svg_names = {path.stem for path in SYMBOLS.glob("*.svg")}
    package_dirs = {
        path.name for path in PACKAGE_SYMBOLS.iterdir() if path.is_dir()
    }
    assert package_dirs == svg_names
    assert {path.name for path in SYMBOLS.iterdir() if path.is_dir()} == set()
    assert list(SYMBOLS.glob("*.ppm")) == []
    assert list(PACKAGE_SYMBOLS.glob("*.ppm")) == []


def test_runtime_symbols_live_inside_package():
    package_dir = (PROJECT / "src" / "led_matrix_ha_display").resolve()
    assert alert_mod.SYMBOLS_DIR == package_dir / "symbols"
    assert validation_mod.SYMBOLS_DIR == package_dir / "symbols"
    for name in ("alert", "battery_low", "zap"):
        assert (alert_mod.SYMBOLS_DIR / name / "64x64.ppm").is_file()


def test_symbols_resolve_from_any_working_directory():
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            symbol_set = alert_mod.load_symbol("battery_low")
            assert symbol_set.select(64, 64).width == 64
            display = {
                "segments": [{"name": "bottom", "top_left": [0, 0],
                              "bottom_right": [63, 63]}],
                "widgets": [{
                    "type": "alert", "segment": "bottom",
                    "display_duration": 2,
                    "alerts": [{
                        "entity": "sensor.x", "condition": "x > 0",
                        "symbol": "battery_low", "text": "Low",
                    }],
                }],
            }
            _, _, _, problems = validation_mod.validate(
                {"ha_url": "http://ha.local:8123", "ha_token": "tok",
                 "update_interval": 30,
                 "led_matrix_driver_root": "/tmp/driver"},
                display,
            )
            assert problems == []
        finally:
            os.chdir(cwd)


def test_generator_targets_packaged_symbols():
    generator = _load_generator()
    assert generator.SOURCE_SYMBOLS_DIR == SYMBOLS
    assert generator.SYMBOLS_DIR == PACKAGE_SYMBOLS


def test_preprocess_svg_sets_canvas_and_remaps_only_dark_achromatic():
    generator = _load_generator()
    svg = (
        '<svg viewBox="0 0 100 100">'
        '<rect fill="#000000"/>'
        '<path stroke="#1A1918"/>'
        '<circle fill="#f50003"/>'
        '<path fill="none" stroke="#5d0c0f"/>'
        '</svg>'
    )
    result = generator.preprocess_svg(svg)
    assert 'width="512"' in result
    assert 'height="512"' in result
    assert 'fill="#ffffff"' in result  # root default + #000 remapped
    assert 'stroke="#ffffff"' in result  # #1A1918 remapped
    assert 'fill="#f50003"' in result  # chromatic colour preserved
    assert 'fill="none"' in result
    assert 'stroke="#5d0c0f"' in result  # dark red chromatic preserved


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
