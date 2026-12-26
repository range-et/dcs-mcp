def __init__(self) -> None:
    self.state = GateState()
    self.preroll: deque[bytes] = deque(maxlen=PREROLL_FRAMES)
    self.buffer = bytearray()
