def dcs_bios_installed(profile: Path) -> bool:
    scripts = profile / 'Scripts'
    export = scripts / 'Export.lua'
    if not (scripts / 'DCS-BIOS').is_dir():
        return False
    if not export.is_file():
        return False
    text = export.read_text(encoding='utf-8', errors='replace')
    text = re.sub(r'(?<!-)--\[(=*)\[.*?\]\1\]', '', text, flags=re.DOTALL)
    text = re.sub(r'--[^\n]*', '', text)
    return 'dcs-bios' in text.lower()
