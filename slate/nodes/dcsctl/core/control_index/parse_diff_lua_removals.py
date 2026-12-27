def parse_diff_lua_removals(diff_data: dict[str, Any], device_name: str = 'Keyboard') -> dict[str, tuple[str, ...]]:
    return parse_diff_lua_bindings(diff_data, device_name, field='removed')
