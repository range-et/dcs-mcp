def interrupt(self) -> None:
    self._cancel.set()
    fn = getattr(self._fallback, 'interrupt', None)
    if callable(fn):
        fn()
