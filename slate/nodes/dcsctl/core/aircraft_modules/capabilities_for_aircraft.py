def capabilities_for_aircraft(aircraft: str) -> AircraftCapabilities:
    ac = aircraft.strip()
    if ac == 'TF-51D':
        res = AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, is_warbird=True, armed=False, ag_capable=False, sensor_note='Unarmed warbird trainer — no radar or weapons')
    elif ac in ('P-51D', 'P-51D-30-NA'):
        res = AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, is_warbird=True, sensor_note='No A/A fire-control radar — optical K-14 gyro gunsight only')
    elif ac in ('F-86F_FC', 'MiG-15bis_FC'):
        res = AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, sensor_note='No A/A search radar — optical gunsight only')
    elif ac == 'A-4E-C':
        res = AircraftCapabilities(aa_radar='none', carrier_capable=True, aar_type='drogue', has_autothrottle=True, sensor_note='APG-53A is A/G mapping/ranging only — no A/A lock radar')
    elif ac in ('A-10A', 'Su-25', 'Su-25T'):
        res = AircraftCapabilities(aa_radar='none', aar_type='boom' if ac == 'A-10A' else 'none', sensor_note='No A/A radar — optical/TV/laser A/G sensors and IR Fox-2 tone only')
    elif ac == 'F-5E-3_FC':
        res = AircraftCapabilities(aa_radar='wvr', sensor_note='WVR AN/APQ-159 radar only (no BVR missiles)')
    elif ac == 'F-15C':
        res = AircraftCapabilities(aar_type='boom', ag_capable=False)
    elif ac in ('F-16C_50', 'F-22A'):
        res = AircraftCapabilities(aar_type='boom')
    elif ac in ('FA-18C_hornet', 'F-14A-135-GR', 'F-14B', 'F-14BU', 'Su-33'):
        res = AircraftCapabilities(carrier_capable=True, aar_type='drogue', has_autothrottle=True)
    else:
        res = AircraftCapabilities()
    return res
