def _bindings_reply(profile: Path, raw_query: str) -> str:
    cleaned = raw_query.strip()
    ac, rest = split_aircraft_query(cleaned)
    if not ac:
        first, _, tail = cleaned.partition(' ')
        if first and (profile / 'dcsctl' / f'catalog-{dcs_tools.normalize_aircraft(first)}.tsv').is_file():
            ac, rest = first, tail.strip()
    data = dcs_tools.search_bindings(profile, rest, ac) if ac else dcs_tools.search_bindings(profile, cleaned)
    controls = data.get('controls', [])
    if not controls:
        return f"{data['aircraft']}: no matching controls for '{cleaned}'."
    shown = data.get('matched', data.get('count', len(controls)))
    lines = [f"{data['aircraft']} controls ({shown} shown):"]
    for item in controls:
        binds = ', '.join(item.get('bindings') or []) or 'Unbound'
        lines.append(f"- {item['label']} [{item['category']}]: {binds}")
    return '\n'.join(lines)
