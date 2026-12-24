def _permission(self) -> None:
    if not self.store.settings().commands_enabled or self.stop.is_set():
        raise InvalidInputError("Mission commands are disabled or cancelled.")
