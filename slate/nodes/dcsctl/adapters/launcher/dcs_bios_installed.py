def dcs_bios_installed(profile: Path) -> bool:
    scripts = profile / 'Scripts'
    export = scripts / 'Export.lua'
    if not (scripts / 'DCS-BIOS').is_dir():
        return False
    if not export.is_file():
        return False
    return 'dcs-bios' in export.read_text(encoding='utf-8', errors='replace').lower()
