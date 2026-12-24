def start_listening(self) -> bool:
    if self.state != "idle":
        return False
    self.capture.start()
    self.state = "listening"
    return True
