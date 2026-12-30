def clear_recent(self) -> None:
    with self._lock:
        self._recent.clear()
