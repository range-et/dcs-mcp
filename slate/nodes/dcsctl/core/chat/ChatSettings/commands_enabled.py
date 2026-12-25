@property
def commands_enabled(self) -> bool:
    return self.allow_commands if self.cockpit_commands is None else self.cockpit_commands
