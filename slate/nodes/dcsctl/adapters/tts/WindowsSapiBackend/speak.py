def speak(self, text: str) -> None:
    platform: str = sys.platform
    if platform != "win32" or not text.strip():
        return
    env = {**os.environ, "DCSCTL_TTS_TEXT": text}
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _SAPI_SCRIPT],
        env=env,
        check=False,
        timeout=15,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
