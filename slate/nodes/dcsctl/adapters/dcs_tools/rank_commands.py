def rank_commands(tools: list[Any], query: str) -> list[Any]:
    primary, expanded = expand_query_tokens(query)
    prim = {t[:-1] if len(t) > 3 and t.endswith('s') else t for t in primary}
    tokens = {t[:-1] if len(t) > 3 and t.endswith('s') else t for t in expanded if len(t) >= 2} or set(primary)
    if not tokens:
        return list(tools)
    q_raw = set(re.findall(r'[a-z0-9]+', query.lower()))
    lbl_ws = [words(t.label) for t in tools]
    cat_ws = [words(t.category) for t in tools]
    lh = {tok: [any(w.startswith(tok) for w in ws) for ws in lbl_ws] for tok in tokens}
    ch = {tok: [any(w.startswith(tok) for w in ws) for ws in cat_ws] for tok in tokens}
    n = len(tools)
    weight = {tok: math.log(1 + n / max(1, sum(lh[tok][j] or ch[tok][j] for j in range(n)))) * (2.5 if tok in prim else 1.0) for tok in tokens}
    want_cb = bool(primary & {'cb', 'breaker', 'breakers', 'circuit'})
    want_emg = 'emergency' in primary
    pos_q = {'on', 'arm', 'enable', 'engage', 'down', 'dn', 'extend', 'open'}
    neg_q = {'off', 'safe', 'disable', 'disengage', 'up', 'retract', 'close'}
    want_on = bool(q_raw & pos_q) and not (q_raw & neg_q)
    want_off = bool(q_raw & neg_q) and not (q_raw & pos_q)
    want_ap_on = bool(primary & {'autopilot', 'ap'}) and not (q_raw & {'off', 'disengage', 'disconnect', 'paddle'})
    want_wpn_rel = bool(primary & {'pickle', 'rifle', 'magnum', 'bruiser', 'fox1', 'fox2', 'fox3'})
    want_pickle = bool(primary & {'pickle', 'rifle', 'magnum', 'bruiser'})
    want_tgp = bool(primary & {'tgp', 'tpod', 'litening', 'sniper', 'targeting'})
    want_hts = bool(primary & {'hts', 'harm', 'sead'})
    on_sfx = ('- on', '- arm', '- master arm', '- fcr', '- opr', '- xmit', '- main pwr', '- open', '- extend', '- down', '- dn')
    off_sfx = ('- off', '- safe', '- close', '- retract', '- up')
    rel_kw = ('bomb release', 'weapon release', 'weapons: release', 'store release', 'wpn rel', 'weapon fire', 'gun trigger', 'second trigger detent')
    scored: list[tuple[float, int]] = []
    for i, t in enumerate(tools):
        s = sum(weight[tok] * (1.0 if lh[tok][i] else 0.35) for tok in tokens if lh[tok][i] or ch[tok][i])
        if s <= 0:
            continue
        lbl_l = t.label.lower()
        low = lbl_l + ' ' + t.category.lower()
        iface = getattr(t, 'interface', '')
        s *= 0.2 if (not want_cb and ('circuit breaker' in low or lbl_l.startswith('cb ') or ' cb ' in low)) else 1.0
        s *= 0.4 if (not want_emg and 'emergency' in lbl_l) else 1.0
        s *= 0.35 if ' else ' in lbl_l else 1.0
        s *= 0.85 if iface == 'fixed_step' else (0.65 if (iface == 'set_state' and ('button' in lbl_l or 'pushbutton' in lbl_l)) else (1.12 if iface == 'bind' else 1.0))
        s *= 0.25 if (want_ap_on and any(d in lbl_l for d in ('disengage', 'paddle', 'disconnect'))) else 1.0
        s *= 0.2 if (want_wpn_rel and any(r in lbl_l for r in ('- release', 'press/release', 'released'))) else (1.45 if (want_wpn_rel and any(rk in lbl_l for rk in rel_kw)) else (0.35 if (want_pickle and any(sk in lbl_l for sk in ('function', 'selector', 'mode'))) else 1.0))
        s *= 0.4 if (any(v in lbl_l for v in ('volume', 'audio', 'test', 'fov')) and not (q_raw & {'volume', 'audio', 'test', 'fov'})) else 1.0
        s *= 1.25 if ((want_tgp and 'right hdpt' in lbl_l) or (want_hts and 'left hdpt' in lbl_l)) else (0.3 if ((want_tgp and 'left' not in q_raw and 'left hdpt' in lbl_l) or (want_hts and 'right' not in q_raw and 'right hdpt' in lbl_l)) else 1.0)
        s *= 0.7 if ((want_on or want_off) and any(x in lbl_l for x in ('arm/off', 'on/off', 'up/dn', 'up/down'))) else 1.0
        s *= 1.3 if ((want_on and lbl_l.endswith(on_sfx)) or (want_off and lbl_l.endswith(off_sfx))) else (0.5 if ((want_on and lbl_l.endswith(off_sfx)) or (want_off and lbl_l.endswith(on_sfx))) else 1.0)
        scored.append((s, i))
    return [tools[i] for _, i in sorted(scored, key=lambda p: (-p[0], p[1]))]
