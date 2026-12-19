#!/usr/bin/env python3
"""Entry point: validate config, fetch HA data in the background, render.

Usage:
    led-matrix-ha-display        # run until Ctrl-C (or SIGTERM)
    python3 -m led_matrix_ha_display

Exit codes: 0 = clean shutdown, 1 = configuration/environment error.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time

from .compositor import Compositor
from .config import ConfigError, load_display_config, load_global_config
from .custom import CustomHub
from .display import MatrixDisplay, ledcat_path_for_driver_root
from .fetcher import Fetcher, build_fetch_plan
from .ha_client import HomeAssistantClient
from .store import InMemoryStore
from .sync import sync_widgets
from .text import configure_font
from .validation import validate
from .widgets import CustomWidgetBuildError, build_widgets

log = logging.getLogger("led-matrix-ha-display")

# Frame interval while some widget's ticker is scrolling (20 fps); also
# the idle store-poll rate (a revision check is trivial).
FRAME_INTERVAL = 0.05
# Clean shutdown waits at most this long for the fetcher thread.
JOIN_TIMEOUT = 0.5
# How often custom widget source files are checked for modification.
RELOAD_POLL_INTERVAL = 1.0


def _raise_keyboard_interrupt(signum, frame):
    """SIGTERM handler: take the Ctrl-C shutdown path (future systemd use)."""
    raise KeyboardInterrupt


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )

    # 1. Load and validate — nothing is displayed until this passes.
    try:
        raw_global = load_global_config()
        raw_display = load_display_config()
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 1

    settings, segments, widget_cfgs, problems = validate(raw_global, raw_display)
    if problems:
        for problem in problems:
            print(f"configuration error: {problem.format()}", file=sys.stderr)
        print(
            f"{len(problems)} configuration error(s) — nothing displayed",
            file=sys.stderr,
        )
        return 1

    # 2. Resolve the driver submodule (fixed relative path) and build widgets.
    # Font loading happens here and fails fast, before the panel opens.
    ledcat_path = ledcat_path_for_driver_root()
    hub = CustomHub()
    try:
        configure_font()
        widgets = build_widgets(widget_cfgs, segments,
                                stale_after=settings.stale_after,
                                stale_brightness=settings.stale_brightness,
                                custom_hub=hub)
    except CustomWidgetBuildError as exc:
        for problem in exc.problems:
            print(f"configuration error: {problem.format()}",
                  file=sys.stderr)
        print(
            f"{len(exc.problems)} configuration error(s) — nothing displayed",
            file=sys.stderr,
        )
        return 1
    except (RuntimeError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # 3. Wire the decoupling: store + startup fetch plan + fetcher thread.
    # The fetcher writes only to the store; widgets, compositor and ledcat
    # stay owned by this thread (the store's lock is the only shared state).
    client = HomeAssistantClient(settings.ha_url, settings.ha_token)
    store = InMemoryStore()
    plan = build_fetch_plan(widgets, widget_cfgs, client)
    fetcher = Fetcher(plan, store, settings.update_interval)
    fetch_thread = threading.Thread(target=fetcher.run, name="fetcher",
                                    daemon=True)
    compositor = Compositor(segments=segments)

    # SIGTERM takes the same cooperative path as Ctrl-C.
    signal.signal(signal.SIGTERM, _raise_keyboard_interrupt)
    fetch_thread.start()

    def reload_wiring() -> list:
        """Rebuild the fetch plan after a custom widget reload."""
        new_plan = build_fetch_plan(widgets, widget_cfgs, client)
        fetcher.set_plan(new_plan)
        return new_plan.targets

    exit_code = 0
    try:
        with MatrixDisplay(ledcat_path=ledcat_path) as display:
            try:
                run(display, compositor, widgets, store, plan.targets,
                    hub=hub, reload_wiring=reload_wiring)
            finally:
                # Stop fetching before the panel closes: ledcat's stdin EOF
                # then clears the panel.
                fetcher.stop_event.set()
    except KeyboardInterrupt:
        # Ctrl-C / SIGTERM: clean exit (exit 0).
        pass
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        exit_code = 1
    finally:
        fetcher.stop_event.set()      # also covers a failed display open
        fetch_thread.join(timeout=JOIN_TIMEOUT)
    return exit_code


def run(display: MatrixDisplay, compositor: Compositor, widgets: list,
        store: InMemoryStore, targets: list, *, hub: CustomHub | None = None,
        reload_wiring=None) -> None:
    """Decoupled render loop (runs until Ctrl-C / SIGTERM).

    Fetching happens on the fetcher thread; this loop only reads the
    store: sync pushes new results into the widgets it owns, and a frame
    is pushed at 20 fps while any widget animates, otherwise only when
    sync reports changed data. Custom widget source files are polled once
    per second; a successful reload rebuilds the fetch wiring in place.
    """
    clock0 = time.monotonic()
    last_poll = clock0
    while True:
        if hub is not None:
            now = time.monotonic()
            if now - last_poll >= RELOAD_POLL_INTERVAL:
                last_poll = now
                if hub.poll() and reload_wiring is not None:
                    targets = reload_wiring()
        changed = sync_widgets(store, targets)
        if changed or any(w.wants_animation() for w in widgets):
            display.show(compositor.compose(widgets,
                                            time.monotonic() - clock0))
        time.sleep(FRAME_INTERVAL)


if __name__ == "__main__":
    sys.exit(main())
