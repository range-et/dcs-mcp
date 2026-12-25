def find_trackir_conflicts(entries: tuple[ControlEntry, ...], hotkeys: tuple[TrackIRHotkey, ...]) -> tuple[TrackIRConflict, ...]:
    active = [h for h in hotkeys if h.enabled and h.combo.strip()]
    hk_sets = [(h, frozenset(p.strip().lower() for p in h.combo.split('+') if p.strip())) for h in active]
    seen: set[tuple[str, str, str]] = set()
    out: list[TrackIRConflict] = []
    for e in entries:
        if 'trackir' in e.category.lower() or 'trackir' in e.identifier.lower():
            continue
        for raw_b in e.bindings:
            _dev, sep, key_part = raw_b.partition(': ')
            b_clean = key_part.strip() if sep else raw_b.strip()
            is_joy_bind = bool(sep)
            b_tokens = frozenset(p.strip().lower() for p in b_clean.split('+') if p.strip())
            for h, h_tokens in hk_sets:
                hk_is_joy = h.combo.upper().startswith('JOY_')
                if is_joy_bind == hk_is_joy and b_tokens == h_tokens:
                    dedup = (h.action, h.combo, e.label.lower())
                    if dedup not in seen:
                        seen.add(dedup)
                        out.append(TrackIRConflict(hotkey_action=h.action, combo=h.combo, trap=h.trap, control_label=e.label, control_category=e.category, severity=('trapped' if h.trap else 'shared')))
    return tuple(out)
