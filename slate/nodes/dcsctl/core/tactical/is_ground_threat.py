def is_ground_threat(contact: TacticalContact) -> bool:
    low = contact.type_name.lower()
    return any(tok in low for tok in _GROUND_THREAT_TOKENS)
