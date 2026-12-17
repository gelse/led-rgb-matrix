"""Validation of global.json: connection, polling and stale-frame settings."""

from __future__ import annotations

from ..config import GlobalConfig
from .common import (GLOBAL_FILE, Problem, check_brightness, is_int,
                     is_number, unknown_keys)

GLOBAL_KEYS = frozenset({"ha_url", "ha_token", "update_interval",
                        "stale_after", "stale_brightness",
                        "led_matrix_driver_root"})
# Effective stale_after when the key is absent (validation fills it in).
DEFAULT_STALE_AFTER = 120
# Effective stale_brightness when the key is absent (validation fills it in).
DEFAULT_STALE_BRIGHTNESS = 128


def validate_global(raw: dict,
                    problems: list[Problem]) -> GlobalConfig | None:
    unknown_keys(raw, GLOBAL_KEYS, GLOBAL_FILE, "config", problems)
    ok = True

    def add(field: str, message: str, hint: str | None = None) -> None:
        nonlocal ok
        ok = False
        problems.append(Problem(GLOBAL_FILE, field, message, hint))

    if "ha_url" not in raw:
        add("ha_url", 'missing required key "ha_url"',
            "see global.json.example")
    else:
        url = raw["ha_url"]
        if not isinstance(url, str) or not url:
            add("ha_url", f"{url!r} must be a non-empty string",
                'e.g. "http://homeassistant.local:8123"')
        elif not url.startswith(("http://", "https://")):
            add("ha_url", f"{url!r} is not an http(s) URL",
                'start it with http:// or https://, e.g. "http://homeassistant.local:8123"')

    if "ha_token" not in raw:
        add("ha_token", 'missing required key "ha_token"',
            "see global.json.example (HA: Profile -> Long-Lived Access Tokens)")
    else:
        token = raw["ha_token"]
        # Never include the token value in an error message or log line.
        if not isinstance(token, str):
            add("ha_token",
                f"must be a string, got {type(token).__name__}",
                "paste the long-lived access token from Home Assistant")
        elif not token:
            add("ha_token", "must be a non-empty string",
                "paste the long-lived access token from Home Assistant")

    led_matrix_driver_root = None
    if "led_matrix_driver_root" not in raw:
        add("led_matrix_driver_root",
            'missing required key "led_matrix_driver_root"',
            "path to the built rpi-rgb-led-matrix driver checkout, "
            'e.g. "/path/to/led-rgb-matrix/third_party/rpi-rgb-led-matrix"')
    else:
        value = raw["led_matrix_driver_root"]
        if not isinstance(value, str) or not value.strip():
            add("led_matrix_driver_root",
                f"{value!r} must be a non-empty string",
                "path to the built rpi-rgb-led-matrix driver checkout, "
                'e.g. "/path/to/led-rgb-matrix/third_party/rpi-rgb-led-matrix"')
        else:
            led_matrix_driver_root = value

    interval = None
    if "update_interval" not in raw:
        add("update_interval", 'missing required key "update_interval"',
            "seconds between HA fetches, e.g. 30")
    else:
        value = raw["update_interval"]
        if not is_number(value):
            add("update_interval", f"{value!r} must be a number of seconds",
                "e.g. 30")
        elif value <= 0:
            add("update_interval", f"{value!r} must be greater than 0",
                "seconds between HA fetches, e.g. 30")
        else:
            interval = value

    # stale_after is optional: absent means the default grace window.
    stale_after = DEFAULT_STALE_AFTER
    stale_ok = True
    stale_default = "stale_after" not in raw
    if not stale_default:
        value = raw["stale_after"]
        if not is_int(value):
            stale_ok = False
            add("stale_after", f"{value!r} must be an integer number of seconds",
                'e.g. 120; 0 disables')
        elif value < 0:
            stale_ok = False
            add("stale_after", f"{value!r} must be 0 or greater",
                'e.g. 120; 0 disables')
        else:
            stale_after = value

    # Both keys valid: a window at or below the fetch cadence could never
    # appear, so the configuration is fatal (effective value, default 120).
    if stale_ok and interval is not None and 0 < stale_after <= interval:
        if stale_default:
            add("stale_after",
                f"{stale_after} (default) must exceed update_interval: "
                f"{interval} or the grace window can never appear",
                f"set stale_after explicitly above {interval}, or lower "
                "update_interval")
        else:
            add("stale_after",
                f"{stale_after} must exceed update_interval: {interval} "
                "or the grace window can never appear",
                "raise stale_after or lower update_interval (0 = disabled)")

    # stale_brightness is optional: absent means the default dim level.
    stale_brightness = DEFAULT_STALE_BRIGHTNESS
    if "stale_brightness" in raw:
        value = raw["stale_brightness"]
        message = check_brightness(value, "stale_brightness")
        if message:
            # add() already names the key as the entry, so drop the label
            # the helper prepends (file → entry: rule — fix, no repetition).
            add("stale_brightness",
                message.removeprefix("stale_brightness: "),
                "whole number 0-255; 128 ≈ 50 % of the frame")
        else:
            stale_brightness = value

    if not ok:
        return None
    return GlobalConfig(
        ha_url=raw["ha_url"],
        ha_token=raw["ha_token"],
        update_interval=float(raw["update_interval"]),
        stale_after=float(stale_after),
        stale_brightness=float(stale_brightness),
        led_matrix_driver_root=led_matrix_driver_root,
    )
