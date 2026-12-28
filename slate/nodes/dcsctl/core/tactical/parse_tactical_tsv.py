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
            raise InvalidInputError('Malformed tactical snapshot numeric field.')
        return v
    try:
        model_time = _f(hdr[2])
        own_coalition = 2
        bx: float | None = None
        bz: float | None = None
        brief = ''
        contacts: list[TacticalContact] = []
        airbases: list[TacticalAirbase] = []
        events: list[TacticalEvent] = []
        for ln in lines[1:]:
            p = ln.split('\t')
            if len(p) == 2 and p[0] == 'PLAYER':
                own_coalition = int(p[1])
            elif len(p) >= 2 and p[0] == 'BRIEF':
                brief = ' '.join(p[1:]).strip()
            elif len(p) == 3 and p[0] == 'BULLSEYE':
                bx, bz = _f(p[1]), _f(p[2])
            elif len(p) == 10 and p[0] == 'CONTACT':
                contacts.append(TacticalContact(name=p[1], type_name=p[2], coalition=int(p[3]), x=_f(p[4]), y=_f(p[5]), z=_f(p[6]), vx=_f(p[7]), vy=_f(p[8]), vz=_f(p[9])))
            elif len(p) == 6 and p[0] == 'AIRBASE':
                airbases.append(TacticalAirbase(name=p[1], coalition=int(p[2]), x=_f(p[3]), y=_f(p[4]), z=_f(p[5])))
            elif len(p) == 6 and p[0] == 'EVENT':
                eid = int(p[1])
                events.append(TacticalEvent(event_id=eid, kind=DCS_EVENT_NAMES.get(eid, str(eid)), model_time_s=_f(p[2]), initiator=p[3], target=p[4], weapon=p[5]))
    except ValueError as exc:
        raise InvalidInputError('Malformed tactical snapshot numeric field.') from exc
    return TacticalSnapshot(session=hdr[1], model_time_s=model_time, own_coalition=own_coalition, bullseye_x=bx, bullseye_z=bz, mission_brief=brief, contacts=tuple(contacts), airbases=tuple(airbases), events=tuple(events))
