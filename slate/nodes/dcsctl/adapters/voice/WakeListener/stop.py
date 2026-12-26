def stop(self) -> None:
    self.running = False
    self.capture.stop()
