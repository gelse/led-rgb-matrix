"""Sync: the render loop's read side of the store.

sync_widgets pushes cached fetch results into the widgets the main
thread owns, and reports whether anything actually changed so the loop
repaints only on change. It never touches Home Assistant — the store is
the single source of data.

Two gates, in order:
1. revision wake — while the store's revision is 0 no batch has landed,
   so there is nothing to sync;
2. equality gate — per leaf, the entry is applied only when its result
   differs from what the widget already holds for that key (`entry.result
   != widget.result_for(key)`); identical data means no widget call and
   no repaint. HistoryResult is a frozen dataclass, so the comparison is
   by value (series dicts included) rather than by identity.
"""

from __future__ import annotations

from .store import DataStore


def sync_widgets(store: DataStore, targets: list) -> bool:
    """Apply new fetch results from the store to their target widgets.

    targets: (key, leaf_widget) pairs from FetchPlan.targets. The
    equality-gate baseline is widget.result_for(key): single-result
    widgets keep it on widget.result, while multi-entity widgets such as
    Alert keep one per store key. State leaves go through widget.update();
    history leaves go through widget.update_history() and are then
    followed by `widget.result = entry.result`.

    Returns True when at least one widget was updated (→ repaint).
    """
    if store.revision() == 0:
        return False
    entries = store.snapshot()
    changed = False
    for key, widget in targets:
        entry = entries.get(key)
        if entry is None or entry.result == widget.result_for(key):
            continue
        if widget.NEEDS_HISTORY:
            widget.update_history(entry.result)
            # Gate baseline: sync assigns result after update_history().
            widget.result = entry.result
        else:
            widget.update(entry.result, key=key)
        changed = True
    return changed
