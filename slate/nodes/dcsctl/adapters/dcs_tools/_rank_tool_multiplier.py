def _rank_tool_multiplier(tool: Any, q_raw: set[str], primary: set[str], hornet: bool) -> float:
    lbl_l = tool.label.lower()
    low = lbl_l + ' ' + tool.category.lower()
    iface = getattr(tool, 'interface', '')
    want_cb = bool(primary & {'cb', 'breaker', 'breakers', 'circuit'})
    want_emg = 'emergency' in primary
    want_on = bool(q_raw & _POS_Q) and not (q_raw & _NEG_Q)
    want_off = bool(q_raw & _NEG_Q) and not (q_raw & _POS_Q)
    want_ap_on = bool(primary & {'autopilot', 'ap'}) and not (q_raw & {'off', 'disengage', 'disconnect', 'paddle'})
    want_fox = bool(primary & {'fox1', 'fox2', 'fox3'})
    want_pickle = bool(primary & {'pickle', 'rifle', 'magnum', 'bruiser'})
    want_wpn_rel = want_fox or want_pickle
    want_unlock = bool(primary & {'unlock', 'undesignate', 'deselect'}) or (bool(primary & {'break', 'drop', 'clear', 'cancel', 'release'}) and 'lock' in primary)
    want_aacq = 'lock' in primary and not want_unlock and not (q_raw & {'tdc', 'depress'})
    want_hacq = want_aacq and bool(q_raw & _HACQ_KW)
    want_tgp = bool(primary & {'tgp', 'tpod', 'litening', 'sniper', 'targeting'})
    want_hts = bool(primary & {'hts', 'harm', 'sead'})
    m = 1.0
    m *= 0.02 if (('get new plane' in lbl_l or 'respawn' in lbl_l) and 'respawn' not in q_raw) else 1.0
    m *= 0.02 if (any(s in lbl_l for s in _SAFETY_DEMOTE) and not (q_raw & _SAFETY_ALLOW)) else 1.0
    m *= 0.15 if ('break' in q_raw and 'lock' not in q_raw and ('break lock' in lbl_l or 'unlock' in lbl_l)) else 1.0
    m *= 0.2 if (not want_cb and ('circuit breaker' in low or lbl_l.startswith('cb ') or ' cb ' in low)) else 1.0
    m *= 0.4 if (not want_emg and 'emergency' in lbl_l) else 1.0
    m *= 0.35 if ' else ' in lbl_l else 1.0
    m *= 1.25 if (hornet and 'master arm' in lbl_l and iface == 'set_state') else (0.85 if iface == 'fixed_step' else (0.65 if (iface == 'set_state' and ('button' in lbl_l or 'pushbutton' in lbl_l)) else (1.12 if iface == 'bind' else 1.0)))
    m *= 0.25 if (want_ap_on and any(d in lbl_l for d in ('disengage', 'paddle', 'disconnect'))) else 1.0
    m *= 0.05 if (want_unlock and not want_wpn_rel and any(rk in lbl_l for rk in _REL_KW)) else 1.0
    m *= 0.2 if (want_wpn_rel and any(r in lbl_l for r in ('- release', 'press/release', 'released'))) else (2.4 if (want_fox and hornet and 'gun trigger - second detent' in lbl_l) else (0.3 if (want_fox and hornet and 'weapon release button' in lbl_l) else (1.45 if (want_wpn_rel and any(rk in lbl_l for rk in _REL_KW)) else (0.35 if (want_pickle and any(sk in lbl_l for sk in ('function', 'selector', 'mode'))) else 1.0))))
    m *= 0.03 if ((want_aacq or want_unlock) and any(b in lbl_l for b in _BAD_LOCK)) else (0.05 if (want_unlock and ('sensor control switch - right' in lbl_l or 'target management switch - up' in lbl_l or ('target lock' in lbl_l and 'unlock' not in lbl_l))) else (4.0 if (want_hacq and 'sensor control switch - fwd' in lbl_l) else (4.0 if (want_aacq and not want_hacq and ('sensor control switch - right' in lbl_l or 'target management switch - up' in lbl_l)) else (3.5 if (want_unlock and any(u in lbl_l for u in ('undesignate', 'unlock', 'target management switch - down', 'return to search'))) else (0.15 if (want_aacq and 'sensor control switch - depress' in lbl_l) else (0.45 if (want_aacq and 'throttle designator controller - depress' in lbl_l) else 1.0))))))
    m *= 0.4 if (any(v in lbl_l for v in ('volume', 'audio', 'test', 'fov')) and not (q_raw & {'volume', 'audio', 'test', 'fov'})) else 1.0
    m *= 1.25 if ((want_tgp and 'right hdpt' in lbl_l) or (want_hts and 'left hdpt' in lbl_l)) else (0.3 if ((want_tgp and 'left' not in q_raw and 'left hdpt' in lbl_l) or (want_hts and 'right' not in q_raw and 'right hdpt' in lbl_l)) else 1.0)
    m *= 0.7 if ((want_on or want_off) and any(x in lbl_l for x in ('arm/off', 'on/off', 'up/dn', 'up/down'))) else 1.0
    m *= 1.3 if ((want_on and lbl_l.endswith(_ON_SFX)) or (want_off and lbl_l.endswith(_OFF_SFX))) else (0.5 if ((want_on and lbl_l.endswith(_OFF_SFX)) or (want_off and lbl_l.endswith(_ON_SFX))) else 1.0)
    return float(m)
