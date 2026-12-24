def poll(self, ptt_key: str) -> Literal["start", "stop", "none"]:
    vk = ptt_vk_code(ptt_key)
    if vk is None:
        if self._held:
            self._held = False
            return "stop"
        return "none"
    pressed = self.poller.is_pressed(vk)
    if pressed and not self._held:
        self._held = True
        return "start"
    if not pressed and self._held:
        self._held = False
        return "stop"
    return "none"
