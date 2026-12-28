def set_muted(self, muted: bool) -> None:
    with self._lock:
        self.muted = muted
        if muted:
            self._items = ()
    if muted:
        self.interrupt(clear_queue=False)
