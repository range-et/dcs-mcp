def call(profile: Path, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == 'simulator_status' and not arguments:
        return dcs_tools.identity(profile)
    if name == 'list_workflows' and set(arguments) <= {'aircraft'}:
        ac = arguments.get('aircraft', '')
        if not isinstance(ac, str):
            raise ValueError('Aircraft must be a string.')
        return dcs_tools.list_workflows(profile, ac)
    if name == 'get_workflow' and set(arguments) <= {'workflow', 'aircraft'}:
        wf, ac = arguments.get('workflow'), arguments.get('aircraft', '')
        if not (isinstance(wf, str) and wf.strip()) or not isinstance(ac, str):
            raise ValueError('Workflow lookup requires a workflow string.')
        return dcs_tools.get_workflow(profile, wf, ac)
    if name == 'search_commands' and set(arguments) <= {'query', 'offset', 'aircraft'}:
        query, offset, ac = arguments.get('query'), arguments.get('offset', 0), arguments.get('aircraft', '')
        if not isinstance(query, str) or type(offset) is not int or not isinstance(ac, str):
            raise ValueError('Search needs a query and integer offset.')
        return dcs_tools.list_commands(profile, query, offset, ac) if ac else dcs_tools.list_commands(profile, query, offset)
    if name == 'browse_command_tree' and set(arguments) <= {'branch', 'phase', 'aircraft', 'limit'}:
        br, ph, ac, lim = arguments.get('branch', ''), arguments.get('phase', ''), arguments.get('aircraft', ''), arguments.get('limit', 24)
        if not (isinstance(br, str) and isinstance(ph, str) and isinstance(ac, str) and type(lim) is int):
            raise ValueError('browse_command_tree requires string args and integer limit.')
        return dcs_tools.browse_command_tree(profile, br, ph, ac, lim)
    if name == 'search_bindings' and set(arguments) <= {'query', 'aircraft', 'only_bound'}:
        query, ac, ob = arguments.get('query', ''), arguments.get('aircraft', ''), arguments.get('only_bound', False)
        if not (isinstance(query, str) and isinstance(ac, str) and isinstance(ob, bool)):
            raise ValueError('Search bindings requires string query/aircraft and boolean only_bound.')
        return dcs_tools.search_bindings(profile, query, ac, ob)
    if name == 'search_telemetry' and set(arguments) <= {'query', 'offset'}:
        query, offset = arguments.get('query'), arguments.get('offset', 0)
        if not isinstance(query, str) or type(offset) is not int:
            raise ValueError('Search needs a query and integer offset.')
        return dcs_tools.telemetry_fields(profile, query, offset)
    if name == 'read_telemetry' and set(arguments) == {'identifiers'}:
        ids = arguments['identifiers']
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValueError('Telemetry identifiers must be a list of strings.')
        return dcs_tools.observe(profile, ids)
    if name == 'tactical_picture' and set(arguments) == {'mode'}:
        mode = arguments['mode']
        if not isinstance(mode, str) or mode not in ('picture', 'divert'):
            raise ValueError('tactical_picture requires mode picture or divert.')
        return dcs_tools.tactical_brief(profile, mode)
    if name == 'get_vector' and set(arguments) <= {'target'}:
        tgt = arguments.get('target', 'bandit')
        if not isinstance(tgt, str):
            raise ValueError('get_vector target must be a string.')
        return dcs_tools.get_vector(profile, tgt)
    if name == 'awacs_call' and set(arguments) == {'mode'}:
        mode = arguments['mode']
        if not isinstance(mode, str):
            raise ValueError('awacs_call requires a mode string.')
        return cockpit_ops.awacs_call(profile, mode)
    raise ValueError('Unknown read tool or invalid arguments.')
