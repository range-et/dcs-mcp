def stop_listening(self) -> bytes:
    if self.state != "listening":
        return b""
    try:
        pcm16 = self.capture.stop()
    except Exception:
        self.state = "idle"
        raise
    if len(pcm16) < MIN_RECORD_BYTES or compute_rms_pcm16(pcm16) < SILENCE_RMS_THRESHOLD:
        self.state = "idle"
        return b""
    self.state = "transcribing"
    return pcm16
