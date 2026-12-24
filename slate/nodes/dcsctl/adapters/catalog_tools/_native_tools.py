def _native_tools(profile: Path, aircraft: str) -> list[Tool]:
    status_file = profile / 'dcsctl' / 'status.txt'
    try:
        if status_file.is_file():
            bindings = native_commands.catalogue(profile, aircraft)
        else:
            bindings = cached_bindings(profile, aircraft)
    except (DcsctlError, OSError):
        bindings = cached_bindings(profile, aircraft)

    label_map = {
        'Navigation lights': 'Toggle navigation lights',
        'Anti-collision lights': 'Toggle anti-collision lights',
        'Gear Light Near/Far/Off': 'Cycle landing light near/far/off'
    }

    tools = []
    for binding in bindings:
        label = label_map.get(binding.description, binding.description)
        axis = binding.identifier.startswith('axis_')
        tools.append(Tool(
            'axis' if axis else 'native',
            binding.identifier,
            'axis' if axis else 'bind',
            label,
            binding.category,
            json.dumps({'type': 'number', 'minimum': -1, 'maximum': 1}) if axis else '',
            unavailable=binding.unavailable
        ))
    return tools
