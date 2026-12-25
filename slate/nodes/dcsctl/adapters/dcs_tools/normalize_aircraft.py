def normalize_aircraft(aircraft: str) -> str:
    mapping = {
        'f-18': 'FA-18C_hornet', 'f18': 'FA-18C_hornet', 'fa-18': 'FA-18C_hornet',
        'fa18': 'FA-18C_hornet', 'fa-18c': 'FA-18C_hornet', 'fa18c': 'FA-18C_hornet',
        'f-18c': 'FA-18C_hornet', 'f18c': 'FA-18C_hornet', 'f/a-18': 'FA-18C_hornet',
        'f/a-18c': 'FA-18C_hornet', 'hornet': 'FA-18C_hornet', 'fa-18c_hornet': 'FA-18C_hornet',
        'f-16': 'F-16C_50', 'f16': 'F-16C_50', 'f-16c': 'F-16C_50', 'f16c': 'F-16C_50',
        'f-16cm': 'F-16C_50', 'f16cm': 'F-16C_50', 'f-16c_50': 'F-16C_50', 'viper': 'F-16C_50',
        'falcon': 'F-16C_50', 'f-14': 'F-14B', 'f14': 'F-14B', 'f-14b': 'F-14B', 'f14b': 'F-14B',
        'tomcat': 'F-14B', 'f-14a': 'F-14A-135-GR', 'f14a': 'F-14A-135-GR',
        'f-14a-135-gr': 'F-14A-135-GR', 'f-14bu': 'F-14BU', 'f-15': 'F-15C', 'f15': 'F-15C',
        'f-15c': 'F-15C', 'f15c': 'F-15C', 'eagle': 'F-15C', 'p-51': 'P-51D', 'p51': 'P-51D',
        'p-51d': 'P-51D', 'p-51d-30-na': 'P-51D-30-NA', 'mustang': 'P-51D', 'tf-51d': 'TF-51D',
        'a-10': 'A-10A', 'a10': 'A-10A', 'a-10a': 'A-10A', 'a10a': 'A-10A', 'su-27': 'Su-27',
        'su-33': 'Su-33', 'su-25': 'Su-25', 'su-25a': 'Su-25', 'su-25t': 'Su-25T', 'j-11a': 'J-11A',
        'mig-29': 'MiG-29A', 'mig-29a': 'MiG-29A', 'mig-29s': 'MiG-29S', 'mig-29g': 'MiG-29G',
        'f-5e': 'F-5E-3_FC', 'f5e': 'F-5E-3_FC', 'f-5e_fc': 'F-5E-3_FC', 'f-5e-3_fc': 'F-5E-3_FC',
        'f-86': 'F-86F_FC', 'f86': 'F-86F_FC', 'f-86_fc': 'F-86F_FC', 'f-86f_fc': 'F-86F_FC',
        'sabre': 'F-86F_FC', 'mig-15': 'MiG-15bis_FC', 'mig15': 'MiG-15bis_FC',
        'mig-15bis_fc': 'MiG-15bis_FC', 'a-4': 'A-4E-C', 'a4': 'A-4E-C', 'a-4e': 'A-4E-C',
        'a4e': 'A-4E-C', 'a-4e-c': 'A-4E-C', 'skyhawk': 'A-4E-C', 'f-22': 'F-22A', 'f22': 'F-22A',
        'f-22a': 'F-22A', 'f22a': 'F-22A', 'raptor': 'F-22A'
    }
    cleaned = aircraft.strip()
    if not cleaned:
        return ''
    return mapping.get(cleaned.lower(), cleaned)
