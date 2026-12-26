def stop(self) -> None:
    if not self.running:
        return
    self.running = False
    self.capture.stop()
