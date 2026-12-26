def feed(self, frame: bytes) -> bytes | None:
    rms = compute_rms_pcm16(frame)
    self.state, event = gate_step(self.state, rms)
    if event == 'start':
        self.buffer = bytearray(b''.join(self.preroll))
        self.buffer.extend(frame)
        self.preroll.clear()
        return None
    if event == 'end':
        self.buffer.extend(frame)
        utterance = bytes(self.buffer)
        self.buffer = bytearray()
        return utterance
    if event == 'drop':
        self.buffer = bytearray()
        return None
    if self.state.active:
        self.buffer.extend(frame)
    else:
        self.preroll.append(frame)
    return None
