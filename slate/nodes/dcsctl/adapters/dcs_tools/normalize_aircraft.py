def normalize_aircraft(aircraft: str) -> str:
    mapping = {
        'f-18': 'FA-18C_hornet', 'f18': 'FA-18C_hornet', 'fa-18': 'FA-18C_hornet',
        'fa18': 'FA-18C_hornet', 'fa-18c': 'FA-18C_hornet', 'fa18c': 'FA-18C_hornet',
        'f-18c': 'FA-18C_hornet', 'f18c': 'FA-18C_hornet', 'f/a-18': 'FA-18C_hornet',
        'f/a-18c': 'FA-18C_hornet', 'hornet': 'FA-18C_hornet', 'fa-18c_hornet': 'FA-18C_hornet',
        'f-14': 'F-14B', 'f14': 'F-14B', 'f-14b': 'F-14B', 'f14b': 'F-14B',
        'tomcat': 'F-14B', 'f-14a': 'F-14A-135-GR', 'f14a': 'F-14A-135-GR',
        'f-14bu': 'F-14BU', 'f-15': 'F-15C', 'f15': 'F-15C', 'f-15c': 'F-15C',
        'f15c': 'F-15C', 'eagle': 'F-15C', 'p-51': 'P-51D', 'p51': 'P-51D',
        'p-51d': 'P-51D', 'mustang': 'P-51D', 'tf-51d': 'TF-51D', 'a-10': 'A-10A',
        'a-10a': 'A-10A', 'su-27': 'Su-27', 'su-33': 'Su-33', 'su-25': 'Su-25',
        'su-25t': 'Su-25T', 'j-11a': 'J-11A', 'mig-29': 'MiG-29A', 'mig-29a': 'MiG-29A',
        'mig-29s': 'MiG-29S', 'mig-29g': 'MiG-29G'
    }
    cleaned = aircraft.strip()
    if not cleaned:
        return ''
    return mapping.get(cleaned.lower(), cleaned)
