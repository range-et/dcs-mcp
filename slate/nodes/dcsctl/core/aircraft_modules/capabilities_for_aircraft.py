def capabilities_for_aircraft(aircraft: str) -> AircraftCapabilities:
    by_ac: dict[str, AircraftCapabilities] = {
        'TF-51D': AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, is_warbird=True, armed=False, ag_capable=False, sensor_note='Unarmed warbird trainer — no radar or weapons'),
        'UH-60L': AircraftCapabilities(aa_radar='none', armed=False, ag_capable=False, sensor_note='Unarmed utility helicopter — no radar or weapons'),
        'MB-339A': AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, sensor_note='Light jet trainer/attack — optical gunsight only, no A/A radar'),
        'P-51D': AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, is_warbird=True, sensor_note='No A/A fire-control radar — optical K-14 gyro gunsight only'),
        'P-51D-30-NA': AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, is_warbird=True, sensor_note='No A/A fire-control radar — optical K-14 gyro gunsight only'),
        'F-86F_FC': AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, sensor_note='No A/A search radar — optical gunsight only'),
        'MiG-15bis_FC': AircraftCapabilities(aa_radar='none', has_cms=False, has_rwr=False, sensor_note='No A/A search radar — optical gunsight only'),
        'A-4E-C': AircraftCapabilities(aa_radar='none', carrier_capable=True, aar_type='drogue', has_autothrottle=True, sensor_note='APG-53A is A/G mapping/ranging only — no A/A lock radar'),
        'A-10A': AircraftCapabilities(aa_radar='none', aar_type='boom', has_ag_lock=True, has_tgp=False, sensor_note='No A/A radar — optical/TV/laser A/G sensors and IR Fox-2 tone only'),
        'Su-25': AircraftCapabilities(aa_radar='none', aar_type='none', has_ag_lock=True, has_tgp=True, sensor_note='No A/A radar — optical/TV/laser A/G sensors and IR Fox-2 tone only'),
        'Su-25T': AircraftCapabilities(aa_radar='none', aar_type='none', has_ag_lock=True, has_tgp=True, sensor_note='No A/A radar — optical/TV/laser A/G sensors and IR Fox-2 tone only'),
        'F-5E-3_FC': AircraftCapabilities(aa_radar='wvr', sensor_note='WVR AN/APQ-159 radar only (no BVR missiles)'),
        'F-15C': AircraftCapabilities(aar_type='boom', ag_capable=False),
        'F-16C_50': AircraftCapabilities(aar_type='boom', has_ag_lock=True, has_tgp=True),
        'F-22A': AircraftCapabilities(aar_type='boom'),
        'FA-18C_hornet': AircraftCapabilities(carrier_capable=True, aar_type='drogue', has_autothrottle=True, has_ag_lock=True, has_tgp=True),
        'F-14A-135-GR': AircraftCapabilities(carrier_capable=True, aar_type='drogue', has_autothrottle=True, has_ag_lock=True, has_tgp=True),
        'F-14B': AircraftCapabilities(carrier_capable=True, aar_type='drogue', has_autothrottle=True, has_ag_lock=True, has_tgp=True),
        'F-14BU': AircraftCapabilities(carrier_capable=True, aar_type='drogue', has_autothrottle=True, has_ag_lock=True, has_tgp=True),
        'Su-33': AircraftCapabilities(carrier_capable=True, aar_type='drogue', has_autothrottle=True),
    }
    return by_ac.get(aircraft.strip(), AircraftCapabilities())
