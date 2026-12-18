"""Tests for the ledcat subprocess driver and startup error handling."""

import io
import logging
import sys
import tempfile
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from led_matrix_ha_display import main as main_mod  # noqa: E402
from led_matrix_ha_display import validation as validation_mod  # noqa: E402
from led_matrix_ha_display.display import (  # noqa: E402
    MatrixDisplay,
    ledcat_path_for_driver_root,
)
from led_matrix_ha_display.widgets import alert as alert_mod  # noqa: E402


def test_default_ledcat_path_is_relative_submodule():
    assert ledcat_path_for_driver_root() == Path(
        "third_party/rpi-rgb-led-matrix/examples-api-use/ledcat")


def test_popen_oserror_becomes_runtime_error():
    with tempfile.TemporaryDirectory() as tmp:
        ledcat = Path(tmp) / "ledcat"
        ledcat.write_text("#!/bin/sh\n", encoding="utf-8")
        ledcat.chmod(0o644)  # present, but not executable
        try:
            MatrixDisplay(ledcat_path=ledcat)
        except RuntimeError as exc:
            assert "could not launch ledcat" in str(exc), exc
            assert str(ledcat) in str(exc), exc
        else:
            assert False, "expected RuntimeError for non-executable ledcat"


def test_main_prints_error_and_exits_1_for_malformed_symbol():
    raw_global = {
        "ha_url": "http://ha.local:8123",
        "ha_token": "tok",
        "update_interval": 30,
    }
    raw_display = {
        "segments": [{"name": "main", "top_left": [0, 0],
                      "bottom_right": [63, 63]}],
        "widgets": [{
            "type": "alert", "segment": "main",
            "display_duration": 2,
            "alerts": [{
                "entity": "sensor.x", "condition": "x > 0",
                "symbol": "broken", "text": "Broken",
            }],
        }],
    }
    originals = (main_mod.load_global_config, main_mod.load_display_config,
                 main_mod.configure_font, logging.basicConfig,
                 validation_mod.SYMBOLS_DIR, alert_mod.SYMBOLS_DIR)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "symbols"
        (root / "broken").mkdir(parents=True)
        (root / "broken" / "16x16.ppm").write_bytes(b"P6\n16 16\n255\nshort")
        main_mod.load_global_config = lambda: raw_global
        main_mod.load_display_config = lambda: raw_display
        main_mod.configure_font = lambda: None
        logging.basicConfig = lambda **kwargs: None
        validation_mod.SYMBOLS_DIR = root
        alert_mod.SYMBOLS_DIR = root
        stderr = io.StringIO()
        try:
            with redirect_stderr(stderr):
                exit_code = main_mod.main()
        finally:
            (main_mod.load_global_config, main_mod.load_display_config,
             main_mod.configure_font, logging.basicConfig,
             validation_mod.SYMBOLS_DIR, alert_mod.SYMBOLS_DIR) = originals
    message = stderr.getvalue()
    assert exit_code == 1, exit_code
    assert "error:" in message, message
    assert "malformed PPM" in message, message
    assert "Traceback" not in message, message


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
