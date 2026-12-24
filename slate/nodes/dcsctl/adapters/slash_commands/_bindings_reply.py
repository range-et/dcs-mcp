def _bindings_reply(profile: Path, raw_query: str) -> str:
    cleaned = raw_query.strip()
    first, _, rest = cleaned.partition(' ')
    prefixes = ('F-14', 'F14', 'F-15', 'F15', 'FA-18', 'FA18', 'F-18', 'F18', 'F/A-18', 'HORNET', 'F-16', 'A-10', 'P-51', 'TF-51', 'AH-64', 'SU-', 'MIG-', 'TOMCAT', 'EAGLE', 'MUSTANG')
    has_cat = bool(first) and ((profile / 'dcsctl' / f'catalog-{dcs_tools.normalize_aircraft(first)}.tsv').is_file() or first.upper().startswith(prefixes))
    data = dcs_tools.search_bindings(profile, rest.strip(), first) if has_cat else dcs_tools.search_bindings(profile, cleaned)
    controls = data.get('controls', [])
    if not controls:
        return f"{data['aircraft']}: no matching controls for '{cleaned}'"
    shown = data.get('matched', data.get('count', len(controls)))
    lines = [f"{data['aircraft']} controls ({shown} shown):"]
    for item in controls:
        binds = ', '.join(item.get('bindings') or []) or 'Unbound'
        lines.append(f"- {item['label']} [{item['category']}]: {binds}")
    return '\n'.join(lines)
