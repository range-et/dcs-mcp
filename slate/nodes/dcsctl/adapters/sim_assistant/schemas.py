def schemas() -> list[dict[str, Any]]:
    definitions: list[tuple[str, str, dict[str, Any]]] = [
        ('simulator_status', 'Read current aircraft/session and flight status.', {}),
        ('list_workflows', 'List manual-grounded aircraft workflows (cold start, carrier launch, takeoff, landing, radar lock).', {'aircraft': {'type': 'string'}}),
        ('get_workflow', 'Get a workflow protocol pre-hydrated with installed command IDs, physical keybinds, and telemetry checks in one call.', {'workflow': {'type': 'string'}, 'aircraft': {'type': 'string'}}),
        ('search_commands', 'Find installed aircraft commands, slash IDs, and keybinds.', {'query': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0}, 'aircraft': {'type': 'string'}}),
        ('search_bindings', 'Search physical keyboard/HOTAS keybinds and controls offline or live.', {'query': {'type': 'string'}, 'aircraft': {'type': 'string'}, 'only_bound': {'type': 'boolean'}}),
        ('search_telemetry', 'Discover DCS-BIOS output fields by description, ID or category.', {'query': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0}}),
        ('read_telemetry', 'Read fresh values for discovered DCS-BIOS field IDs.', {'identifiers': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 30}}),
        ('execute_command', 'Execute an explicitly requested command discovered in this turn.', {'command_id': {'type': 'string'}, 'value': {'type': ['string', 'number', 'null']}}),
        ('escalate', 'Request the stronger cloud model or clarification.', {'reason': {'type': 'string'}}),
        ('answer', 'Answer the user with grounded workflows, controls, keybinds, or telemetry.', {'message': {'type': 'string'}})
    ]
    optional_keys = {'offset', 'aircraft', 'only_bound'}
    return [
        {
            'type': 'function',
            'function': {
                'name': name,
                'description': desc,
                'parameters': {
                    'type': 'object',
                    'properties': props,
                    'required': [k for k in props if k not in optional_keys],
                    'additionalProperties': False
                }
            }
        }
        for name, desc, props in definitions
    ]
