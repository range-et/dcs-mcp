def close(self) -> None:
    self.ptt.reset()
    if self.state == "listening":
        try:
            self.capture.stop()
        finally:
            self.state = "idle"
    close_fn = getattr(self.capture, "close", None)
    if callable(close_fn):
        close_fn()
