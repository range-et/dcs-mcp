def vk_to_dcs_key(key_code: int) -> str:
    low = key_code & 0xFF
    special = {
        8: 'Back', 9: 'Tab', 13: 'Enter', 19: 'Pause', 27: 'Esc',
        32: 'Space', 33: 'PageUp', 34: 'PageDown', 35: 'End', 36: 'Home',
        45: 'Insert', 46: 'Delete', 145: 'Scroll'
    }

    if 112 <= low <= 135:
        base = f'F{low - 111}'
    elif 65 <= low <= 90 or 48 <= low <= 57:
        base = chr(low)
    elif 96 <= low <= 105:
        base = f'Num{low - 96}'
    elif low in special:
        base = special[low]
    else:
        base = f'VK_{low}'

    mods = []
    if key_code & 0x200:
        mods.append('LCtrl')
    if key_code & 0x400:
        mods.append('LAlt')
    if key_code & 0x100:
        mods.append('LShift')

    return '+'.join([*mods, base])
