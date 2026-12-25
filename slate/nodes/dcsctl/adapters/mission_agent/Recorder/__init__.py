def __init__(self, path: Path, secret: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    self.path, self.secret = path, secret
    self.lock = threading.Lock()
