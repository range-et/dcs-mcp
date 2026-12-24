def at(self, path: DataPath) -> LuaValue:
    current: LuaValue = self.value
    for key in path:
        if not isinstance(current, dict) or key not in current:
            raise InvalidInputError("Edit target does not exist.")
        current = current[key]
    return current
