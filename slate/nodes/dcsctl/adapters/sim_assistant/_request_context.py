def _request_context(settings: Any, text: str, discovered: dict[str, tuple[str, str, str, str]]) -> tuple[str, list[dict[str, Any]]]:
    tools = schemas()
    found, live_ctx, air_brk, profile = _resolve_live_context(settings, text)
    if found is None:
        return SYSTEM, tools
    ac, sess = str(found.get('aircraft', '')), str(found.get('session', ''))
    jester = ac.upper().startswith('F-14')
    if not jester:
        tools = [t for t in tools if t['function']['name'] != 'command_jester']
    lines: list[str] = []
    wf_note, live_note = '', ''
    low_t = text.lower()
    ask_jester = bool(re.search(r'\b(?:jester|iceman)\b', low_t))
    brk_in = air_brk and ('speedbrake IN' in live_ctx or any(w in low_t for w in ('pop', 'board', 'slow', 'extend', 'deploy', 'out'))) and not bool(re.search(r'\b(?:retract|stow|close|off|in)\b', low_t))
    if sess not in ('', 'offline') and ac:
        if live_ctx:
            live_note = '\n' + live_ctx
        for row in found.get('commands', [])[:CONTEXT_CANDIDATES]:
            lbl, unav, iface = str(row.get('label', '')), str(row.get('unavailable') or ''), str(row.get('interface', ''))
            if unav:
                if 'destructive' in unav.lower() or 'blocked' in unav.lower():
                    lines.append(f'- [BLOCKED] {lbl}: {unav}')
                continue
            if row['id'] in discovered or _skip_candidate(text, ac, lbl, iface, ask_jester, air_brk, brk_in):
                continue
            val_p = (row.get('arguments') or {}).get('properties', {}).get('value', {}) if isinstance(row.get('arguments'), dict) else {}
            vhint = f" [set_state int {val_p.get('minimum', 0)}..{val_p.get('maximum', 1)}]" if iface == 'set_state' else ''
            discovered[row['id']] = (ac, sess, lbl, iface)
            lines.append(f"- {row['id']}: {lbl} [{row.get('category', '')}]{vhint}")
        wf = None
        if not air_brk and not found.get('sim'):
            try:
                wf = dcs_tools.get_workflow(profile, text, ac)
            except (DcsctlError, OSError, ValueError, KeyError):
                wf = None
        if wf is not None:
            added = 0
            for row in wf.get('commands', []):
                wlbl, wf_if = str(row.get('label', '')), str(row.get('interface', ''))
                if row.get('unavailable') or row['id'] in discovered or _skip_candidate(text, ac, wlbl, wf_if, ask_jester):
                    continue
                wf_vh = str(row.get('value_hint') or '')
                tag = f'workflow {wf_if} {wf_vh}'.strip() if wf_if in ('set_state', 'axis', 'jester') and wf_vh else 'workflow'
                discovered[row['id']] = (ac, sess, wlbl, wf_if)
                lines.append(f"- {row['id']}: {wlbl} [{tag}]")
                added += 1
            if added:
                wf_note = f"\nRelevant procedure ({wf.get('title', '')}): {wf.get('summary', '')}"
    note = 'F-14 Jester/RIO commands are available through command_jester.' if jester else 'This aircraft has no Jester/RIO; never use F-14 commands.'
    sim_tag = f" [{found['sim']}]" if found.get('sim') else ''
    head = f'\nLive aircraft: {ac}{sim_tag} (session {sess}). {note}{live_note}{wf_note}'
    if not lines:
        return SYSTEM + head + ' No installed command matched these words; for an action, call search_commands with other keywords or highlight_switch to box a 3D switch.', tools
    return SYSTEM + head + '\nInstalled commands matching this request, already discovered (for an action call execute_command directly: pass value null for bind/action/fixed_step, or an integer in the shown range for set_state; for a question ignore them):\n' + '\n'.join(lines), tools
