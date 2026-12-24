def control(self, identifier: str) -> BiosControl | None:
    return next((c for c in self.controls if c.identifier == identifier), None)
