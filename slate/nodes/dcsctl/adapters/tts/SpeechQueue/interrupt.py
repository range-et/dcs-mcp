def interrupt(self, clear_queue: bool = True) -> None:
    if clear_queue:
        with self._lock:
            self._items = ()
    fn = getattr(self.backend, 'interrupt', None)
    if callable(fn):
        fn()
