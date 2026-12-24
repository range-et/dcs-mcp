def family_for_aircraft(aircraft: str) -> str:
    key = aircraft.strip().lower()
    if not key:
        return ''
    fc3 = {'f-15', 'f15', 'f-15c', 'f15c', 'eagle', 'fc3', 'a-10', 'a-10a', 'su-25', 'su-25t', 'su-27', 'su-33', 'j-11a', 'mig-29', 'mig-29a', 'mig-29g', 'mig-29s'}
    f14 = {'f-14', 'f14', 'f-14b', 'f14b', 'f-14a', 'f14a', 'f-14a-135-gr', 'f-14bu', 'tomcat'}
    fa18 = {'f-18', 'f18', 'fa-18', 'fa18', 'fa-18c', 'fa18c', 'f-18c', 'f18c', 'f/a-18', 'f/a-18c', 'fa-18c_hornet', 'hornet', 'ea-18g', 'fa-18e', 'fa-18f'}
    p51 = {'p-51', 'p51', 'p-51d', 'p-51d-30-na', 'tf-51d', 'mustang'}
    if key in fc3:
        return 'F-15C'
    if key in f14:
        return 'F-14B'
    if key in fa18:
        return 'FA-18C_hornet'
    if key in p51:
        return 'P-51D'
    return aircraft.strip()
