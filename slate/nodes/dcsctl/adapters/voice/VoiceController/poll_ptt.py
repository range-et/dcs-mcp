def poll_ptt(self, ptt_key: str) -> Literal["start", "stop", "none"]:
    return self.ptt.poll(ptt_key)
