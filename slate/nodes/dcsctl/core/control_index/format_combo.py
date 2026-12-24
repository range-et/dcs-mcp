def format_combo(key: str, reformers: list[str] | tuple[str, ...] = (), device: str = "Keyboard") -> str:
    key = key.strip()
    if not key:
        return ''
    refs = [r.strip() for r in reformers if r.strip()]
    combo = '+'.join([*refs, key])
    dev = re.sub(r'\s*\{[^}]*\}', '', device).strip().replace('Radiomaster ', '', 1).strip()
    if dev.endswith(' Joystick'):
        dev = dev[:-9].strip()
    if not dev or dev.lower() == 'keyboard':
        return combo
    return f'{dev}: {combo}'
