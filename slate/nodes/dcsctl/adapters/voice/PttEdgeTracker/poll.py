def poll(self, ptt_key: str) -> Literal["start", "stop", "none"]:
    joy = parse_joy_ptt(ptt_key)
    if joy is not None:
        joy_fn = getattr(self.poller, 'is_joy_button_pressed', None)
        pressed = bool(joy_fn(joy[0], joy[1])) if callable(joy_fn) else False
    else:
        vk = ptt_vk_code(ptt_key)
        if vk is None:
            if self._held:
                self._held = False
                return 'stop'
            return 'none'
        pressed = self.poller.is_pressed(vk)
    if pressed and not self._held:
        self._held = True
        return 'start'
    if not pressed and self._held:
        self._held = False
        return 'stop'
    return 'none'
