def _skip_candidate(
    text: str,
    ac: str,
    lbl: str,
    iface: str,
    ask_jester: bool,
    air_brk: bool = False,
    brk_in: bool = False,
    phase: FlightPhase = "offline",
    under_threat: bool = False,
) -> bool:
    _ = (text, ac, ask_jester, air_brk, brk_in, under_threat)
    ll = lbl.lower()
    if (iface == 'bind' and ' else ' in ll) or (iface == 'set_state' and ('button' in ll or 'pushbutton' in ll)):
        return True
    if iface != 'bind' and ('gun trigger' in ll or 'weapon release' in ll):
        return True
    if iface == 'jester':
        return True
    if phase in ('bvr_combat', 'wvr_dogfight') and 'landing gear' in ll:
        return True
    return phase in ('takeoff_climb', 'cruise_nav', 'bvr_combat', 'wvr_dogfight', 'aar_refuel') and any(g in ll for g in ('wheel brake', 'parking brake', 'nose wheel', 'nosewheel', 'chock', 'wing fold', 'launch bar', 'catapult'))
