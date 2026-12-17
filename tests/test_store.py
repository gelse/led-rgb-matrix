"""Tests for the DataStore abstraction: Entry, ABC, InMemoryStore."""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import time  # noqa: E402

from led_matrix_ha_display.store import DataStore, Entry, InMemoryStore  # noqa: E402


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------


def test_entry_is_frozen():
    entry = Entry(result="r", fetched_at=1.0, version=1)
    try:
        entry.result = "other"
    except AttributeError:
        pass
    else:
        raise AssertionError("Entry must be frozen")


def test_entry_stamps_fields():
    before = time.time()
    entry = Entry(result=42, fetched_at=before, version=3)
    assert entry.result == 42
    assert entry.fetched_at == before
    assert entry.version == 3


# ---------------------------------------------------------------------------
# DataStore ABC
# ---------------------------------------------------------------------------


def test_abc_uninstantiable():
    try:
        DataStore()
    except TypeError:
        pass
    else:
        raise AssertionError("DataStore ABC must not be instantiable")


def test_abc_declares_four_methods():
    for name in ("put", "get", "snapshot", "revision"):
        assert getattr(DataStore, name).__isabstractmethod__


# ---------------------------------------------------------------------------
# InMemoryStore: put/get
# ---------------------------------------------------------------------------


def test_put_then_get_returns_entry():
    store = InMemoryStore()
    store.put("state:sensor.a", "payload")
    entry = store.get("state:sensor.a")
    assert isinstance(entry, Entry)
    assert entry.result == "payload"


def test_get_missing_key_is_none():
    assert InMemoryStore().get("nope") is None


def test_put_stamps_fetched_at_and_version():
    store = InMemoryStore()
    before = time.time()
    store.put("k", "v")
    after = time.time()
    entry = store.get("k")
    assert before <= entry.fetched_at <= after
    assert entry.version == 1


def test_put_overwrites_previous_entry():
    store = InMemoryStore()
    store.put("k", "old")
    store.put("k", "new")
    assert store.get("k").result == "new"
    assert store.get("k").version == 2


# ---------------------------------------------------------------------------
# InMemoryStore: revision / snapshot
# ---------------------------------------------------------------------------


def test_revision_starts_at_zero_and_increments_per_put():
    store = InMemoryStore()
    assert store.revision() == 0
    store.put("a", 1)
    assert store.revision() == 1
    store.put("b", 2)
    store.put("a", 3)   # every put counts, not every new key
    assert store.revision() == 3


def test_entry_version_matches_revision_at_put_time():
    store = InMemoryStore()
    store.put("a", 1)
    store.put("b", 2)
    assert store.get("a").version == 1
    assert store.get("b").version == 2


def test_snapshot_returns_all_entries():
    store = InMemoryStore()
    store.put("a", 1)
    store.put("b", 2)
    snap = store.snapshot()
    assert set(snap) == {"a", "b"}
    assert snap["a"].result == 1
    assert snap["b"].result == 2


def test_snapshot_is_a_copy():
    store = InMemoryStore()
    store.put("a", 1)
    snap = store.snapshot()
    snap["a"] = Entry(result=99, fetched_at=0.0, version=0)
    snap["b"] = Entry(result=99, fetched_at=0.0, version=0)
    assert store.get("a").result == 1
    assert store.get("b") is None


def test_snapshot_on_empty_store_is_empty():
    assert InMemoryStore().snapshot() == {}


# ---------------------------------------------------------------------------
# Concurrency smoke (one writer, one reader)
# ---------------------------------------------------------------------------


def test_concurrent_puts_and_reads_are_consistent():
    store = InMemoryStore()
    n_puts = 200
    errors: list[Exception] = []
    stop = threading.Event()

    def writer():
        try:
            for i in range(n_puts):
                store.put(f"k{i}", i)
        except Exception as exc:  # pragma: no cover - failure path
            errors.append(exc)
        finally:
            stop.set()

    def reader():
        try:
            while not stop.is_set():
                snap = store.snapshot()
                rev = store.revision()
                # revision never shrinks; snapshot keys never exceed it
                assert len(snap) <= rev
                assert rev <= n_puts
        except Exception as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=writer),
               threading.Thread(target=reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    assert store.revision() == n_puts
    assert len(store.snapshot()) == n_puts


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
