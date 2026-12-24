@property
def gear_enabled(self) -> bool:
    return self.allow_gear if self.cockpit_commands is None else self.cockpit_commands
