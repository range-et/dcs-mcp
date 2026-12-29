def parse_tactical_tsv(text: str) -> TacticalSnapshot:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise InvalidInputError('Empty tactical snapshot.')
    hdr = lines[0].split('\t')
    if len(hdr) != 3 or hdr[0] != '1':
        raise InvalidInputError('Invalid tactical snapshot header.')
    def _f(s: str) -> float:
        v = float(s)
        if not math.isfinite(v):
            raise ValueError('nan')
        return v
    own_coalition, player_name, bx, bz, brief = 2, '', None, None, ''
    wps, contacts, airbases, events = [], [], [], []
    try:
        model_time = _f(hdr[2])
        for ln in lines[1:]:
            p = ln.split('\t')
            if p[0] == 'PLAYER' and len(p) >= 2:
                own_coalition = int(p[1])
                player_name = p[2].strip() if len(p) >= 3 else player_name
            elif p[0] == 'BRIEF' and len(p) >= 2:
                brief = ' '.join(p[1:]).strip()
            elif p[0] == 'BULLSEYE' and len(p) == 3:
                bx, bz = _f(p[1]), _f(p[2])
            elif p[0] == 'WAYPOINT' and len(p) == 5:
                wps.append(TacticalWaypoint(name=p[1], x=_f(p[2]), y=_f(p[3]), z=_f(p[4])))
            elif p[0] == 'CONTACT' and len(p) == 10:
                contacts.append(TacticalContact(name=p[1], type_name=p[2], coalition=int(p[3]), x=_f(p[4]), y=_f(p[5]), z=_f(p[6]), vx=_f(p[7]), vy=_f(p[8]), vz=_f(p[9])))
            elif p[0] == 'AIRBASE' and len(p) in (6, 7):
                airbases.append(TacticalAirbase(name=p[1], coalition=int(p[2]), x=_f(p[3]), y=_f(p[4]), z=_f(p[5]), category=p[6].strip().upper() if len(p) == 7 else ''))
            elif p[0] == 'EVENT' and len(p) == 6:
                eid = int(p[1])
                events.append(TacticalEvent(event_id=eid, kind=DCS_EVENT_NAMES.get(eid, str(eid)), model_time_s=_f(p[2]), initiator=p[3], target=p[4], weapon=p[5]))
    except ValueError as exc:
        raise InvalidInputError('Malformed tactical snapshot numeric field.') from exc
    return TacticalSnapshot(session=hdr[1], model_time_s=model_time, own_coalition=own_coalition, player_name=player_name, bullseye_x=bx, bullseye_z=bz, mission_brief=brief, waypoints=tuple(wps), contacts=tuple(contacts), airbases=tuple(airbases), events=tuple(events))
