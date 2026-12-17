#!/usr/bin/env python3
"""Run every tests/test_*.py module without pytest (none installed on the Pi).

Usage:  python3 tests/run_all.py
Exits non-zero when any test fails.  Individual files still run standalone:
        python3 tests/test_validation.py
"""

import importlib.util
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent


def _configure_font_for_tests() -> None:
    """Configure the BDF font from config/global.json so widget tests can build.

    Uses the real configured driver root (no hardcoded path in source).
    """
    sys.path.insert(0, str(PROJECT / "src"))
    from led_matrix_ha_display.config import load_global_config
    from led_matrix_ha_display.text import configure_font
    from led_matrix_ha_display.validation import validate

    raw = load_global_config(PROJECT / "config" / "global.json")
    settings, _, _, problems = validate(raw, {"segments": [], "widgets": []})
    if problems or settings is None:
        # Fall back: try reading the field directly so font-dependent tests
        # still run when other config is incomplete.
        root = raw.get("led_matrix_driver_root")
        if isinstance(root, str) and root.strip():
            configure_font(root)
        return
    configure_font(settings.led_matrix_driver_root)


def main() -> int:
    _configure_font_for_tests()
    total = passed = 0
    failed: list[str] = []
    for path in sorted(HERE.glob("test_*.py")):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception:
            print(f"FAIL {path.stem}: import error")
            traceback.print_exc()
            failed.append(f"{path.stem} (import)")
            continue
        tests = sorted(
            (name, fn)
            for name, fn in vars(module).items()
            if name.startswith("test_") and callable(fn)
        )
        for name, fn in tests:
            total += 1
            try:
                fn()
                passed += 1
                print(f"ok   {path.stem}.{name}")
            except Exception as exc:
                failed.append(f"{path.stem}.{name}")
                print(f"FAIL {path.stem}.{name}: {exc!r}")
                traceback.print_exc()
    print(f"\n{passed}/{total} tests passed")
    if failed:
        print("failed:")
        for name in failed:
            print(f"  - {name}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
