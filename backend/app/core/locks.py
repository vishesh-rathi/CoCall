from uuid import UUID
from weakref import WeakValueDictionary

import anyio


class KeyedLocks[K]:
    """One lock per key on the event loop. Only holders and waiters keep a lock alive."""

    def __init__(self) -> None:
        self._locks = WeakValueDictionary[K, anyio.Lock]()

    def for_key(self, key: K) -> anyio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            self._locks[key] = lock = anyio.Lock()
        return lock


# A purge must exclude file writes from the first listing through the database cascade.
meeting_files = KeyedLocks[UUID]()
