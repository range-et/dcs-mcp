def family_for_aircraft(aircraft: str) -> str:
    key = aircraft.strip().lower()
    if not key:
        return ''
    groups = (
        ('F-15C', {'f-15', 'f15', 'f-15c', 'f15c', 'eagle', 'fc3', 'a-10', 'a-10a', 'su-25', 'su-25t', 'su-27', 'su-33', 'j-11a', 'mig-29', 'mig-29a', 'mig-29g', 'mig-29s', 'f-5e-3_fc', 'f-5e_fc', 'f-86f_fc', 'f-86_fc', 'mig-15bis_fc'}),
        ('F-14B', {'f-14', 'f14', 'f-14b', 'f14b', 'f-14a', 'f14a', 'f-14a-135-gr', 'f-14bu', 'tomcat'}),
        ('FA-18C_hornet', {'f-18', 'f18', 'fa-18', 'fa18', 'fa-18c', 'fa18c', 'f-18c', 'f18c', 'f/a-18', 'f/a-18c', 'fa-18c_hornet', 'hornet', 'ea-18g', 'fa-18e', 'fa-18f'}),
        ('F-16C_50', {'f-16', 'f16', 'f-16c', 'f16c', 'f-16cm', 'f16cm', 'f-16c_50', 'viper', 'falcon'}),
        ('P-51D', {'p-51', 'p51', 'p-51d', 'p-51d-30-na', 'tf-51d', 'mustang'}),
        ('A-4E-C', {'a-4', 'a4', 'a-4e', 'a4e', 'a-4e-c', 'skyhawk'}),
        ('F-22A', {'f-22', 'f22', 'f-22a', 'f22a', 'raptor'})
    )
    for fam, aliases in groups:
        if key in aliases:
            return fam
    return aircraft.strip()
