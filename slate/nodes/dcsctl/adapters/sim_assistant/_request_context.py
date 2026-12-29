def _request_context(
    settings: Any,
    text: str,
    discovered: dict[str, tuple[str, str, str, str]],
) -> tuple[str, list[dict[str, Any]]]:
    tools = schemas()
    found, live_ctx, air_brk, profile = _resolve_live_context(settings, text)
    if found is None:
        return SYSTEM, tools
    phase, under_t = parse_phase_from_context(live_ctx)
    ac, sess = str(found.get('aircraft', '')), str(found.get('session', ''))
    jester = ac.upper().startswith('F-14')
    if not jester:
        tools = [t for t in tools if t['function']['name'] != 'command_jester']
    lines: list[str] = []
    wf_note = ''
    live_note = ''
    low_t = text.lower()
    ask_jester = bool(re.search(r'\b(?:jester|iceman)\b', low_t))
    brk_in = air_brk and ('speedbrake IN' in live_ctx or any(w in low_t for w in ('pop', 'board', 'slow', 'extend', 'deploy', 'out'))) and not bool(re.search(r'\b(?:retract|stow|close|off|in)\b', low_t))
    if sess not in ('', 'offline') and ac:
        if live_ctx:
            live_note = '\n' + live_ctx
        lines, wf_note = _collect_context_candidates(found, profile, text, ac, sess, air_brk, brk_in, phase, under_t, ask_jester, discovered)
    note = 'F-14 Jester/RIO commands are available through command_jester.' if jester else 'This aircraft has no Jester/RIO; never use F-14 commands.'
    mode_ln = '\nJoker mode: TEACHING (guided — box 1 switch and wait for pilot)' if getattr(settings, 'teaching_mode', False) else '\nJoker mode: ACTION (execute immediately — never ask say do it)'
    sim_tag = f" [{found['sim']}]" if found.get('sim') else ''
    head = f'\nLive aircraft: {ac}{sim_tag} (session {sess}). {note}{mode_ln}{live_note}{wf_note}'
    if not lines:
        return SYSTEM + head + ' No installed command matched these words; for an action, call search_commands with other keywords or highlight_switch to box a 3D switch.', tools
    return SYSTEM + head + '\nInstalled commands matching this request, already discovered (for an action call execute_command directly: pass value null for bind/action/fixed_step, or an integer in the shown range for set_state; for a question ignore them):\n' + '\n'.join(lines), tools
