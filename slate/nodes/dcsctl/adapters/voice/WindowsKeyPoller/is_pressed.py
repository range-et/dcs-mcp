def is_pressed(self, vk_code: int) -> bool:
    platform: str = sys.platform
    if platform != "win32":
        return False
    user32 = getattr(ctypes, "windll", None)
    if user32 is None:
        return False
    return bool(user32.user32.GetAsyncKeyState(vk_code) & 0x8000)
