def interrupt(self) -> None:
    self._cancel.set()
    if self._worker is not None:
        self._worker.cancel()
    for proc in list(self._ps_procs):
        with contextlib.suppress(OSError):
            proc.terminate()
