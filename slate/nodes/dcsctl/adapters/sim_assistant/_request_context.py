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
    brk_in = air_brk and ('speedbrake IN' in live_ctx or any(w in text.lower() for w in ('pop', 'board', 'slow', 'extend', 'deploy', 'out'))) and not bool(re.search(r'\b(?:retract|stow|close|off|in)\b', text.lower()))
    if sess not in ('', 'offline') and ac:
        if live_ctx:
            live_note = '\n' + live_ctx
        for row in found.get('commands', [])[:CONTEXT_CANDIDATES]:
            lbl, unav = str(row.get('label', '')), str(row.get('unavailable') or '')
            if unav:
                if 'destructive' in unav.lower() or 'blocked' in unav.lower():
                    lines.append(f'- [BLOCKED] {lbl}: {unav}')
                continue
            if row['id'] in discovered or is_mechanical_lock_mismatch(text, lbl, ac) or evaluate_repeat_guard(text, lbl)[0] == 'mismatch' or (air_brk and any(g in lbl.lower() for g in ('wheel', 'park', 'antiskid', 'anti-skid', 'channel'))) or (brk_in and 'on/off' not in lbl.lower() and bool(re.search(r'\b(?:off|retract|close|stow|in|decrease)\b', lbl.lower()))):
                continue
            iface = str(row.get('interface', ''))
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
                wlbl = str(row.get('label', ''))
                if row.get('unavailable') or row['id'] in discovered or is_mechanical_lock_mismatch(text, wlbl, ac) or evaluate_repeat_guard(text, wlbl)[0] == 'mismatch':
                    continue
                wf_if, wf_vh = str(row.get('interface', '')), str(row.get('value_hint') or '')
                tag = f'workflow {wf_if} {wf_vh}'.strip() if wf_if in ('set_state', 'axis', 'jester') and wf_vh else 'workflow'
                discovered[row['id']] = (ac, sess, wlbl, wf_if)
                lines.append(f"- {row['id']}: {wlbl} [{tag}]")
                added += 1
            if added:
                wf_note = f"\nRelevant procedure ({wf.get('title', '')}): {wf.get('summary', '')}"
    note, sim_tag = ('F-14 Jester/RIO commands are available through command_jester.' if jester else 'This aircraft has no Jester/RIO; never use F-14 commands.'), (f" [{found['sim']}]" if found.get('sim') else '')
    head = f'\nLive aircraft: {ac}{sim_tag} (session {sess}). {note}{live_note}{wf_note}'
    if not lines:
        return SYSTEM + head + ' No installed command matched these words; for an action, call search_commands with other keywords or highlight_switch to box a 3D switch.', tools
    return SYSTEM + head + '\nInstalled commands matching this request, already discovered (for an action call execute_command directly: pass value null for bind/action/fixed_step, or an integer in the shown range for set_state; for a question ignore them):\n' + '\n'.join(lines), tools
