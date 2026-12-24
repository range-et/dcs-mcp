def command(self, semantic: str) -> str | None:
    return dict(self.native).get(semantic)
