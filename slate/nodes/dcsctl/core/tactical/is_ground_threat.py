def is_ground_threat(contact: TacticalContact) -> bool:
    return bool(_GROUND_THREAT_RE.search(contact.type_name.lower()))
