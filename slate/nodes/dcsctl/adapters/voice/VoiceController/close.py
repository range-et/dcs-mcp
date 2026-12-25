def close(self) -> None:
    self.ptt.reset()
    if self.state == "listening":
        try:
            self.capture.stop()
        finally:
            self.state = "idle"
