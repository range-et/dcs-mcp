def warm(self) -> None:
    fn = getattr(self.backend, 'warm', None)
    if callable(fn):
        fn()
