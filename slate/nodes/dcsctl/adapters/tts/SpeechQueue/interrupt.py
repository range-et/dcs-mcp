def interrupt(self, clear_queue: bool = True) -> None:
    with self._lock:
        self._gen += 1
        if clear_queue:
            self._items = ()
    fn = getattr(self.backend, 'interrupt', None)
    if callable(fn):
        fn()
