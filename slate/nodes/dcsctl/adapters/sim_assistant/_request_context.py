def _request_context(
    settings: Any,
    text: str,
    discovered: dict[str, tuple[str, str, str, str]],
) -> tuple[str, list[dict[str, Any]]]:
    tools = schemas()
    if not str(settings.dcs_dir).strip():
        return SYSTEM, tools
    profile = Path(settings.dcs_dir)
    try:
        found = dcs_tools.list_commands(profile, text)
    except (DcsctlError, OSError, ValueError, KeyError):
        return SYSTEM, tools
    ac = str(found.get('aircraft', ''))
    sess = str(found.get('session', ''))
    jester = ac.upper().startswith('F-14')
    if not jester:
        tools = [t for t in tools if t['function']['name'] != 'command_jester']
    lines: list[str] = []
    wf_note = ''
    if sess not in ('', 'offline') and ac:
        try:
            wf = dcs_tools.get_workflow(profile, text, ac)
        except (DcsctlError, OSError, ValueError, KeyError):
            wf = None
        if wf is not None:
            added = 0
            for row in wf.get('commands', []):
                if row.get('unavailable') or row['id'] in discovered:
                    continue
                discovered[row['id']] = (ac, sess, str(row.get('label', '')), str(row.get('interface', '')))
                lines.append(f"- {row['id']}: {row.get('label', '')} [workflow]")
                added += 1
            if added:
                wf_note = f"\nRelevant procedure ({wf.get('title', '')}): {wf.get('summary', '')}"
        for row in found.get('commands', [])[:CONTEXT_CANDIDATES]:
            if row.get('unavailable') or row['id'] in discovered:
                continue
            discovered[row['id']] = (ac, sess, str(row.get('label', '')), str(row.get('interface', '')))
            lines.append(f"- {row['id']}: {row.get('label', '')} [{row.get('category', '')}]")
    note = 'F-14 Jester/RIO commands are available through command_jester.' if jester else 'This aircraft has no Jester/RIO; never use F-14 commands.'
    head = f'\nLive aircraft: {ac} (session {sess}). {note}{wf_note}'
    if not lines:
        return SYSTEM + head + ' No installed command matched these words; for an action, call search_commands with other keywords.', tools
    return SYSTEM + head + '\nInstalled commands matching this request, already discovered (for an action call execute_command directly with the best id and value null; for a question ignore them):\n' + '\n'.join(lines), tools
