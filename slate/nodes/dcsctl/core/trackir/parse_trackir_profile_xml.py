def parse_trackir_profile_xml(xml_text: str) -> tuple[TrackIRHotkey, ...]:
    up = xml_text.upper()
    if '<!DOCTYPE' in up or '<!ENTITY' in up:
        raise ValueError('Unsafe XML entity declaration rejected.')
    items: list[TrackIRHotkey] = []
    for m in re.finditer(r'<Hotkey>(.*?)</Hotkey>', xml_text, re.DOTALL):
        block = m.group(1)
        nm = re.search(r'<Name>\s*(.*?)\s*</Name>', block)
        if not nm:
            continue
        ky = re.search(r'<Key>\s*(-?\d+)\s*</Key>', block)
        en = re.search(r'<Enable>\s*(\d+)\s*</Enable>', block)
        tr = re.search(r'<Trap>\s*(\d+)\s*</Trap>', block)
        dv = re.search(r'<IsDevice>\s*(\d+)\s*</IsDevice>', block)
        bt = re.search(r'<ButtonID>\s*(-?\d+)\s*</ButtonID>', block)
        is_dev = bool(dv and dv.group(1) == '1')
        btn = int(bt.group(1)) if bt else 0
        key_num = int(ky.group(1)) if ky else 0
        combo = f'JOY_BTN{btn + 1}' if is_dev else vk_to_dcs_key(key_num)
        items.append(TrackIRHotkey(
            action=nm.group(1),
            combo=combo,
            enabled=(not en or en.group(1) == '1'),
            trap=(not tr or tr.group(1) == '1')
        ))
    return tuple(items)
