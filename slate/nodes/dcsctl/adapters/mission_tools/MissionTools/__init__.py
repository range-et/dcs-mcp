def __init__(self, store: ChatStore, stop: threading.Event | None = None) -> None:
    self.store = store
    self.stop = stop if stop is not None else threading.Event()
    self.owner_path = store.path.parent / "mission-owner.json"
    self._owner: dict[str, Any] | None = None
