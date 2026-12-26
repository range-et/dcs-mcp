def _dcs_grid_reason(aircraft: str, cap: str) -> str:
    caps = capabilities_for_aircraft(aircraft)
    checks = (
        ('carrier_ops', not caps.carrier_capable, 'non_carrier_aircraft'),
        ('bvr_radar', caps.aa_radar != 'bvr', 'no_bvr_radar'),
        ('wvr_acm_guns', not caps.armed, 'unarmed_aircraft'),
        ('air_to_ground', not caps.ag_capable, 'no_ag_capability'),
        ('aar_refuel', caps.aar_type == 'none', 'no_aar_capability'),
        ('auto_cms_rwr', not (caps.has_cms and caps.has_rwr), 'no_rwr_or_cms')
    )
    for name, bad, reason in checks:
        if cap == name and bad:
            return reason
    return ''
