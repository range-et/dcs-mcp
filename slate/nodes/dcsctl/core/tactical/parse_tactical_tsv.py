def parse_tactical_tsv(text: str) -> TacticalSnapshot:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise InvalidInputError('Empty tactical snapshot.')
    header = lines[0].split('\t')
    if len(header) != 3 or header[0] != '1':
        raise InvalidInputError('Invalid tactical snapshot header.')
    own_coalition = 2
    bullseye_x: float | None = None
    bullseye_z: float | None = None
    contacts: list[TacticalContact] = []
    airbases: list[TacticalAirbase] = []
    events: list[TacticalEvent] = []
    for line in lines[1:]:
        parts = line.split('\t')
        kind = parts[0]
        if kind == 'PLAYER' and len(parts) == 2:
            own_coalition = int(parts[1])
        elif kind == 'BULLSEYE' and len(parts) == 3:
            bullseye_x = float(parts[1])
            bullseye_z = float(parts[2])
        elif kind == 'CONTACT' and len(parts) == 10:
            contacts.append(TacticalContact(
                name=parts[1], type_name=parts[2], coalition=int(parts[3]),
                x=float(parts[4]), y=float(parts[5]), z=float(parts[6]),
                vx=float(parts[7]), vy=float(parts[8]), vz=float(parts[9])
            ))
        elif kind == 'AIRBASE' and len(parts) == 6:
            airbases.append(TacticalAirbase(
                name=parts[1], coalition=int(parts[2]),
                x=float(parts[3]), y=float(parts[4]), z=float(parts[5])
            ))
        elif kind == 'EVENT' and len(parts) == 6:
            eid = int(parts[1])
            events.append(TacticalEvent(
                event_id=eid,
                kind=DCS_EVENT_NAMES.get(eid, str(eid)),
                model_time_s=float(parts[2]),
                initiator=parts[3],
                target=parts[4],
                weapon=parts[5]
            ))
    return TacticalSnapshot(
        session=header[1],
        model_time_s=float(header[2]),
        own_coalition=own_coalition,
        bullseye_x=bullseye_x,
        bullseye_z=bullseye_z,
        contacts=tuple(contacts),
        airbases=tuple(airbases),
        events=tuple(events)
    )
