"""Configuration loading for the two JSON config files.

Config files are read from the ``config/`` directory under the current
working directory: ``config/global.json`` and ``config/display.json``.
Run the CLI from the directory that holds your config (the repository root
in a checkout, or a runtime directory containing both ``config/`` and the
built driver). The driver submodule is resolved at the fixed relative path
``third_party/rpi-rgb-led-matrix`` under that working directory. There is
no CLI or environment override; the load functions accept an explicit path
for tests and embedding. Load failures (missing file, invalid JSON) raise
ConfigError with a message that says exactly where the problem is; main.py
prints it and exits 1.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

CONFIG_DIR_NAME = "config"
GLOBAL_CONFIG_NAME = "global.json"
DISPLAY_CONFIG_NAME = "display.json"
GLOBAL_EXAMPLE_NAME = "global.json.example"
DISPLAY_EXAMPLE_NAME = "display.json.example"
# Driver submodule checkout, relative to the current working directory
# (the repository root in a checkout).
DRIVER_SUBMODULE_PATH = Path("third_party") / "rpi-rgb-led-matrix"


def config_dir() -> Path:
    """Runtime config directory: ``config/`` under the current directory."""
    return Path.cwd() / CONFIG_DIR_NAME


def global_config_path() -> Path:
    """Default ``global.json`` path resolved against the current directory."""
    return config_dir() / GLOBAL_CONFIG_NAME


def display_config_path() -> Path:
    """Default ``display.json`` path resolved against the current directory."""
    return config_dir() / DISPLAY_CONFIG_NAME


# Snapshots taken at import time for callers that need concrete paths;
# load_* functions resolve the current working directory at call time.
GLOBAL_CONFIG_PATH = global_config_path()
DISPLAY_CONFIG_PATH = display_config_path()
GLOBAL_EXAMPLE_PATH = config_dir() / GLOBAL_EXAMPLE_NAME
DISPLAY_EXAMPLE_PATH = config_dir() / DISPLAY_EXAMPLE_NAME


class ConfigError(Exception):
    """A config file could not be read or parsed (message is user-facing)."""


@dataclass(frozen=True)
class GlobalConfig:
    """Validated connection/polling settings from global.json."""

    ha_url: str
    ha_token: str
    update_interval: float
    stale_after: float
    stale_brightness: float


def _display_path(path: Path) -> str:
    """Path as shown in error messages (relative when under the cwd)."""
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _load_json(path: Path, example_name: str) -> dict:
    shown = _display_path(path)
    if not path.exists():
        raise ConfigError(
            f"{shown}: file not found — "
            f"copy {example_name} to {path.name} and fill it in"
        )
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"{shown}: line {exc.lineno} column "
            f"{exc.colno}: {exc.msg} — fix the JSON syntax"
        ) from exc
    except OSError as exc:
        raise ConfigError(
            f"{shown}: cannot read file: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise ConfigError(
            f"{shown}: expected a JSON object at "
            "the top level — wrap the content in { }"
        )
    return data


def load_global_config(path: Path | None = None) -> dict:
    """Load and return the raw global.json object (validation comes later)."""
    if path is None:
        path = global_config_path()
    return _load_json(Path(path), GLOBAL_EXAMPLE_NAME)


def load_display_config(path: Path | None = None) -> dict:
    """Load and return the raw display.json object (validation comes later)."""
    if path is None:
        path = display_config_path()
    return _load_json(Path(path), DISPLAY_EXAMPLE_NAME)
