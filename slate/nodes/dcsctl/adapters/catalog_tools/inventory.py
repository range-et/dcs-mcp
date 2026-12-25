def inventory(profile: Path, aircraft: str) -> tuple[Tool, ...]:
    has_status = (profile / 'dcsctl/status.txt').is_file()
    has_cache = (profile / 'dcsctl' / f'catalog-{aircraft}.tsv').is_file()
    has_bios = (profile / 'Scripts/DCS-BIOS/doc/json').is_dir()
    if not (has_status or has_cache or has_bios):
        return ()
    tools: list[Tool] = list(_native_tools(profile, aircraft))
    if aircraft in catalog_actions.AIRCRAFT and (has_status or has_bios):
        try:
            cat = bios.load_catalog(bios.definitions(profile), aircraft)
            for ctrl in cat.controls:
                tools.extend(_bios_control_tools(ctrl))
        except (DcsctlError, OSError):
            pass
    if aircraft in native_commands.F14:
        try:
            tools.extend(_jester_tools(aircraft))
        except (DcsctlError, OSError):
            pass
    unique = list(dict.fromkeys(tools))
    counts = Counter(t.name for t in unique)
    return tuple(
        replace(t, alias=f'{t.name[:50]}_{idx:05d}') if counts[t.name] > 1 else t
        for idx, t in enumerate(unique)
    )
