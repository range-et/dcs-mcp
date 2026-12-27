def check_trackir(profile: Path, aircraft: str = '', trackir_dir: Path | None = None) -> dict[str, Any]:
    try:
        ctx = resolve_aircraft(profile, aircraft)
        ac = ctx['aircraft']
    except (DcsctlError, OSError):
        ac = normalize_aircraft(aircraft) or 'F-15C'
    root = trackir_dir if trackir_dir is not None else (Path(os.environ.get('APPDATA', '')) / 'NaturalPoint' / 'TrackIR 5')
    prof_name = 'defaults'
    hotkeys: tuple[TrackIRHotkey, ...] = (
        TrackIRHotkey(action='Center', combo='F12', enabled=True, trap=True),
        TrackIRHotkey(action='Pause', combo='F9', enabled=True, trap=True),
        TrackIRHotkey(action='Precision', combo='F7', enabled=True, trap=True)
    )
    settings_xml = root / 'Settings.xml'
    if root.is_dir() and settings_xml.is_file():
        raw_s = settings_xml.read_bytes()
        txt_s = raw_s.decode('utf-16', errors='ignore') if raw_s[:2] in (b'\xff\xfe', b'\xfe\xff') else raw_s.decode('utf-8', errors='ignore')
        m = re.search(r'<ExclusiveProfile>\s*([^<]+?)\s*</ExclusiveProfile>', txt_s) or re.search(r'<LastProfile>\s*([^<]+?)\s*</LastProfile>', txt_s)
        cand = m.group(1).strip() if m else 'default.xml'
        safe = bool(cand) and Path(cand).name == cand and '..' not in cand
        pdir = root / 'Profiles'
        pfile = (pdir / cand) if safe else None
        if pfile is not None and not pfile.is_file() and not cand.lower().endswith('.xml'):
            pfile = pdir / f'{cand}.xml'
        if pfile is not None and pfile.is_file():
            raw_p = pfile.read_bytes()
            txt_p = raw_p.decode('utf-16', errors='ignore') if raw_p[:2] in (b'\xff\xfe', b'\xfe\xff') else raw_p.decode('utf-8', errors='ignore')
            parsed = parse_trackir_profile_xml(txt_p)
            if parsed:
                prof_name = pfile.name
                hotkeys = parsed
    entries = control_entries(profile, ac)
    conflicts = find_trackir_conflicts(entries, hotkeys)
    return {
        'aircraft': ac,
        'trackir_profile': prof_name,
        'hotkeys': [h.model_dump(mode='json') for h in hotkeys],
        'conflicts': [c.model_dump(mode='json') for c in conflicts]
    }
