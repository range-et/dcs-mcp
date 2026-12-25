def split_aircraft_query(raw_query: str) -> tuple[str, str]:
    cleaned = raw_query.strip()
    if not cleaned:
        return ('', '')
    first, _, rest = cleaned.partition(' ')
    prefixes = (
        'F-14', 'F14', 'TOMCAT', 'F-15', 'F15', 'EAGLE', 'FA-18', 'FA18',
        'F-18', 'F18', 'F/A-18', 'HORNET', 'F-16', 'F16', 'VIPER', 'FALCON',
        'F-5E', 'F5E', 'F-86', 'F86', 'SABRE', 'A-10', 'A10', 'A-4E', 'A4E',
        'A-4', 'A4', 'SKYHAWK', 'F-22', 'F22', 'RAPTOR', 'P-51', 'P51',
        'TF-51', 'MUSTANG', 'AH-64', 'SU-', 'MIG-', 'J-11'
    )
    if first.upper().startswith(prefixes):
        return (first, rest.strip())
    return ('', cleaned)
