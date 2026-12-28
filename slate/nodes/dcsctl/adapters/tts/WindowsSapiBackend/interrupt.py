def interrupt(self) -> None:
    self._cancel.set()
    if self._worker is not None:
        self._worker.cancel()
