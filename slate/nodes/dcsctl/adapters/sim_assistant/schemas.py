def schemas() -> list[dict[str, Any]]:
    definitions: list[tuple[str, str, dict[str, Any]]] = [
        ('simulator_status', 'Read current aircraft/session and flight status.', {}),
        ('list_workflows', 'List manual-grounded aircraft workflows (cold start, carrier launch, takeoff, landing, radar lock).', {'aircraft': {'type': 'string'}}),
        ('get_workflow', 'Get a workflow protocol pre-hydrated with installed command IDs, physical keybinds, and telemetry checks in one call.', {'workflow': {'type': 'string'}, 'aircraft': {'type': 'string'}}),
        ('search_commands', 'Find installed aircraft commands, Jester/RIO radar controls, slash IDs, and keybinds.', {'query': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0}, 'aircraft': {'type': 'string'}}),
        ('search_bindings', 'Search physical keyboard/HOTAS keybinds and controls offline or live.', {'query': {'type': 'string'}, 'aircraft': {'type': 'string'}, 'only_bound': {'type': 'boolean'}}),
        ('search_telemetry', 'Discover DCS-BIOS output fields by description, ID or category.', {'query': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0}}),
        ('read_telemetry', 'Read fresh values for discovered DCS-BIOS field IDs.', {'identifiers': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 30}}),
        ('tactical_picture', 'Read live GCI hostile picture (BRA/clock) or nearest friendly divert airbase.', {'mode': {'type': 'string', 'enum': ['picture', 'divert']}}),
        ('awacs_call', 'NATO brevity AWACS/GCI call (picture, bogey_dope, declare, bullseye, divert).', {'mode': {'type': 'string', 'enum': ['picture', 'bogey_dope', 'declare', 'bullseye', 'divert']}}),
        ('send_radio_menu', 'Send a bounded DCS radio comms menu sequence or preset (e.g. atc,1,1 or open,f10,f2).', {'steps': {'type': 'string'}}),
        ('trigger_view', 'Switch desktop DCS camera view or utility (cockpit, external, flyby, chase, map, kneeboard, active_pause; no VR).', {'name': {'type': 'string'}}),
        ('command_jester', 'Issue a verified Heatblur F-14A/B/BU Jester or Iceman command (e.g. break_lock, tid_100, wcs_tws, iceman_hold).', {'action': {'type': 'string'}}),
        ('build_scenario', 'Generate a launchable Caucasus .miz scenario for an installed aircraft.', {'aircraft': {'type': 'string'}, 'airfield': {'type': 'string'}, 'start_mode': {'type': 'string'}, 'time_of_day': {'type': 'string'}, 'bandit_aircraft': {'type': 'string'}, 'bandit_count': {'type': 'integer', 'minimum': 1, 'maximum': 4}, 'include_awacs': {'type': 'boolean'}, 'include_tanker': {'type': 'boolean'}}),
        ('confirm_pending_action', 'Confirm and execute a staged destructive cockpit command within its 20s TTL.', {}),
        ('execute_command', 'Execute an explicitly requested command discovered in this turn.', {'command_id': {'type': 'string'}, 'value': {'type': ['string', 'number', 'null']}}),
        ('escalate', 'Request the stronger cloud model or clarification.', {'reason': {'type': 'string'}}),
        ('answer', 'Answer the user concisely with grounded actions, tactical picture, workflows, or telemetry.', {'message': {'type': 'string'}})
    ]
    optional_keys = {'offset', 'aircraft', 'only_bound', 'airfield', 'start_mode', 'time_of_day', 'bandit_aircraft', 'bandit_count', 'include_awacs', 'include_tanker'}
    return [
        {
            'type': 'function',
            'function': {
                'name': name,
                'description': desc,
                'parameters': {
                    'type': 'object',
                    'properties': params,
                    'required': [k for k in params if k not in optional_keys],
                    'additionalProperties': False
                }
            }
        }
        for name, desc, params in definitions
    ]
