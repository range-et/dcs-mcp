def _collect_context_candidates(
    found: dict[str, Any],
    profile: Path,
    text: str,
    ac: str,
    sess: str,
    air_brk: bool,
    brk_in: bool,
    phase: FlightPhase,
    under_t: bool,
    ask_jester: bool,
    discovered: dict[str, tuple[str, str, str, str]],
) -> tuple[list[str], str]:
    lines: list[str] = []
    wf_note = ''
    raw_rows = list(found.get('commands', [])[:CONTEXT_CANDIDATES])
    if phase != 'offline':
        raw_rows.sort(key=lambda r: phase_control_relevance(phase, str(r.get('label', '')), text, under_threat=under_t), reverse=True)
    for row in raw_rows:
        lbl = str(row.get('label', ''))
        unav = str(row.get('unavailable') or '')
        iface = str(row.get('interface', ''))
        if unav:
            if 'destructive' in unav.lower() or 'blocked' in unav.lower():
                lines.append(f'- [BLOCKED] {lbl}: {unav}')
            continue
        if row['id'] in discovered or _skip_candidate(text, ac, lbl, iface, ask_jester, air_brk, brk_in, phase, under_t):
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
            if row.get('unavailable') or row['id'] in discovered or _skip_candidate(text, ac, wlbl, wf_if, ask_jester, False, False, phase, under_t):
                continue
            wf_vh = str(row.get('value_hint') or '')
            tag = f'workflow {wf_if} {wf_vh}'.strip() if wf_if in ('set_state', 'axis', 'jester') and wf_vh else 'workflow'
            discovered[row['id']] = (ac, sess, wlbl, wf_if)
            lines.append(f"- {row['id']}: {wlbl} [{tag}]")
            added += 1
        if added:
            wf_note = f"\nRelevant procedure ({wf.get('title', '')}): {wf.get('summary', '')}"
    return lines, wf_note
