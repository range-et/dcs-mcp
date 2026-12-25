def is_joy_button_pressed(self, slot: int, button: int) -> bool:
    platform: str = sys.platform
    if platform != 'win32':
        return False
    windll = getattr(ctypes, 'windll', None)
    if windll is None:
        return False
    if not (0 <= slot <= 15 and 1 <= button <= 32):
        return False
    buf = (ctypes.c_uint32 * 13)()
    buf[0] = 52
    buf[1] = 0x80
    if windll.winmm.joyGetPosEx(slot, ctypes.byref(buf)) != 0:
        return False
    return bool(buf[8] & (1 << (button - 1)))
