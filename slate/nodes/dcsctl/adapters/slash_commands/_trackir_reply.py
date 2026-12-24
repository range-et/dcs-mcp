def _trackir_reply(profile: Path, raw_query: str) -> str:
    data = dcs_tools.check_trackir(profile, raw_query.strip())
    hks = ', '.join(
        f"{h['action']}={h['combo']} ({'trap' if h['trap'] else 'pass'})"
        for h in data.get('hotkeys', [])
        if h.get('enabled')
    ) or 'none'
    lines = [f"TrackIR ({data['trackir_profile']}) vs {data['aircraft']} — active: {hks}"]
    conflicts = data.get('conflicts', [])
    if not conflicts:
        lines.append('No TrackIR hotkey conflicts detected.')
        return '\n'.join(lines)
    for c in conflicts:
        lines.append(
            f"- [{c['severity']}] TrackIR {c['hotkey_action']} ({c['combo']}) "
            f"<-> {c['control_label']} [{c['control_category']}]"
        )
    return '\n'.join(lines)
