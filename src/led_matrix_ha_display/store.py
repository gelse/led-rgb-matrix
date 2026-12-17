"""Shared data store decoupling the fetcher thread from the render loop.

The background fetcher writes fetch results here; the render loop reads
them at sync time. The store is the ONLY object shared between the two
threads — widgets, compositor and ledcat stay owned by the main thread.

Keys are opaque strings in the validation-path vocabulary (see
fetcher.build_fetch_plan): `state:<entity_id>` and
`history:widgets[N]` / `history:widgets[N]/content[i]`.

Thread-safety contract (per plan decision 4): one writer (fetcher) and
one reader (render loop); InMemoryStore guards every mutation with a
threading.Lock so the contract holds even though only one writer exists.
"""

from __future__ import annotations

import abc
import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    """One cached fetch outcome: the opaque result plus its stamps."""

    result: object          # EntityResult / HistoryResult (opaque payload)
    fetched_at: float       # wall-clock time.time() when put() ran
    version: int            # store revision at put time (+1 per put)


class DataStore(abc.ABC):
    """Abstract key-value store for fetch results.

    Keys are opaque strings, results are opaque payloads. Each concrete
    implementation documents its own thread-safety contract; the
    intended deployment is one writer (fetcher) + one reader (render loop).
    """

    @abc.abstractmethod
    def put(self, key: str, result: object) -> None:
        """Store a result, stamping Entry(result, now, revision+1)."""

    @abc.abstractmethod
    def get(self, key: str) -> Entry | None:
        """Return the entry for key, or None if never put."""

    @abc.abstractmethod
    def snapshot(self) -> dict[str, Entry]:
        """Return a copy of all entries keyed by their keys."""

    @abc.abstractmethod
    def revision(self) -> int:
        """Return the +1-per-put counter the reader wakes on."""


class InMemoryStore(DataStore):
    """Dict-backed store guarded by a threading.Lock.

    Thread-safety contract: one writer (fetcher thread) puts results;
    one reader (render loop) calls get/snapshot/revision. The lock makes
    each individual call atomic so the reader never sees a torn state;
    a snapshot is a consistent point-in-time copy.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, Entry] = {}
        self._revision = 0

    def put(self, key: str, result: object) -> None:
        with self._lock:
            self._revision += 1
            self._entries[key] = Entry(
                result=result,
                fetched_at=time.time(),
                version=self._revision,
            )

    def get(self, key: str) -> Entry | None:
        with self._lock:
            return self._entries.get(key)

    def snapshot(self) -> dict[str, Entry]:
        with self._lock:
            return dict(self._entries)

    def revision(self) -> int:
        with self._lock:
            return self._revision
