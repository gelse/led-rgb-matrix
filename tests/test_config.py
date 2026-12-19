"""Tests for config loading (missing file, bad JSON, example files)."""

import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "src"))

from led_matrix_ha_display.config import (  # noqa: E402
    ConfigError,
    display_config_path,
    global_config_path,
    load_display_config,
    load_global_config,
)

REPO_CONFIG = PROJECT / "config"


def test_real_config_files_load():
    """The actual config/ files (created at setup) must parse."""
    global_cfg = load_global_config(REPO_CONFIG / "global.json")
    display_cfg = load_display_config(REPO_CONFIG / "display.json")
    assert set(global_cfg) >= {"ha_url", "ha_token", "update_interval"}
    assert set(display_cfg) >= {"segments", "widgets"}


def test_example_files_load():
    global_cfg = load_global_config(REPO_CONFIG / "global.json.example")
    display_cfg = load_display_config(REPO_CONFIG / "display.json.example")
    assert global_cfg["ha_url"].startswith("http")
    assert "led_matrix_driver_root" not in global_cfg
    assert display_cfg["segments"][0]["name"] == "main"
    assert display_cfg["widgets"][0]["type"] == "slideshow"
    assert display_cfg["widgets"][0]["duration"] == 30
    assert [c["source"] for c in display_cfg["widgets"][0]["content"]] == [
        "widgets/color_radar.py", "widgets/weather.py"
    ]


def _write(tmp: Path, content: str) -> Path:
    path = tmp / "cfg.json"
    path.write_text(content, encoding="utf-8")
    return path


def test_missing_file_explains_fix():
    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "global.json"
        try:
            load_global_config(missing)
            raise AssertionError("expected ConfigError")
        except ConfigError as exc:
            message = str(exc)
            assert "file not found" in message
            assert "global.json.example" in message


def test_invalid_json_reports_line_and_column():
    with tempfile.TemporaryDirectory() as tmp:
        path = _write(Path(tmp), '{\n  "a": 1,\n  "b": }\n')
        try:
            load_display_config(path)
            raise AssertionError("expected ConfigError")
        except ConfigError as exc:
            message = str(exc)
            assert "line 3" in message
            assert "JSON syntax" in message


def test_non_object_top_level_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        path = _write(Path(tmp), "[1, 2, 3]")
        try:
            load_display_config(path)
            raise AssertionError("expected ConfigError")
        except ConfigError as exc:
            assert "JSON object" in str(exc)


def test_missing_file_error_mentions_example_name():
    """The hint names the matching example file for the requested path."""
    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "display.json"
        try:
            load_display_config(missing)
            raise AssertionError("expected ConfigError")
        except ConfigError as exc:
            assert "display.json.example" in str(exc)


def test_json_values_survive_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        payload = {"segments": [], "widgets": [{"min": 0, "max": 100}]}
        path = _write(Path(tmp), json.dumps(payload))
        assert load_display_config(path) == payload


def test_default_configs_resolve_from_working_directory():
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        config_dir = root / "config"
        config_dir.mkdir()
        (config_dir / "global.json").write_text(
            json.dumps({"ha_url": "http://ha.local:8123", "ha_token": "tok",
                        "update_interval": 30}),
            encoding="utf-8",
        )
        (config_dir / "display.json").write_text(
            json.dumps({"segments": [], "widgets": []}),
            encoding="utf-8",
        )
        os.chdir(root)
        try:
            assert global_config_path() == config_dir / "global.json"
            assert display_config_path() == config_dir / "display.json"
            global_cfg = load_global_config()
            display_cfg = load_display_config()
        finally:
            os.chdir(cwd)
        assert global_cfg == {"ha_url": "http://ha.local:8123",
                              "ha_token": "tok", "update_interval": 30}
        assert display_cfg == {"segments": [], "widgets": []}


def test_default_config_missing_points_at_cwd_config():
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        os.chdir(root)
        try:
            load_global_config()
            raise AssertionError("expected ConfigError")
        except ConfigError as exc:
            message = str(exc)
            assert "config/global.json" in message
            assert "file not found" in message
            assert "global.json.example" in message
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
