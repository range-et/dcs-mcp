def __init__(self, poller: KeyPoller | None = None) -> None:
    self.poller: KeyPoller = poller or WindowsKeyPoller()
    self._held = False
