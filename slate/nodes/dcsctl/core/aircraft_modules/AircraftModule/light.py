def light(self, kind: str) -> tuple[str, int, int] | None:
    return {kind: (identifier, off, on) for kind, identifier, off, on in self.lights}.get(kind)
