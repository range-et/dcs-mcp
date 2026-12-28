def find_clickable_switch(
    switches: tuple[ClickableSwitch, ...], query: str, limit: int = 5
) -> tuple[ClickableSwitch, ...]:
    def _toks(s: str) -> set[str]:
        low = re.sub(r'\b(?:air[\s-]+to[\s-]+ground|a[-/]g)\b', ' ag ', re.sub(r'\b(?:air[\s-]+to[\s-]+air|a[-/]a)\b', ' aa ', s.lower()))
        return {w[:-1] if len(w) > 3 and w.endswith('s') else w for w in re.findall(r'[a-z0-9]+', low)}
    q_all = _toks(query)
    if not q_all:
        return ()
    generic = {'switch', 'button', 'knob', 'handle', 'lever', 'control', 'panel', 'select', 'selector', 'pushbutton', 'toggle', 'left', 'right', 'up', 'down', 'fwd', 'aft', 'the', 'my', 'for', 'to', 'on', 'off', 'in', 'out', 'of', 'and'}
    danger = {'jettison', 'emergency', 'disconnect', 'abort'}
    spec = q_all - generic
    if not spec:
        spec = q_all
    scored: list[tuple[float, str, ClickableSwitch]] = []
    for sw in switches:
        hint_w = _toks(sw.hint)
        words = hint_w | _toks(sw.element_name)
        spec_hits = sum(1.0 for t in spec if (t in words if len(t) <= 2 else any(w.startswith(t) for w in words)))
        if spec_hits <= 0:
            continue
        if len(spec) >= 2 and spec_hits < min(2.0, len(spec)) and not any(t in hint_w and len(t) >= 5 for t in spec):
            continue
        gen_hits = sum(0.2 for t in (q_all - spec) if any(w.startswith(t) for w in hint_w))
        ratio = spec_hits / len(spec)
        exact_bonus = sum(0.25 for t in spec if t in hint_w)
        cb_pen = 0.25 if ('cb' in words and 'cb' not in spec and 'breaker' not in spec) else 1.0
        dan_pen = 0.15 if ((hint_w & danger) and not (q_all & danger)) else 1.0
        prec = 1.0 / (1.0 + 0.05 * len(hint_w - q_all))
        scored.append(((ratio + exact_bonus + gen_hits) * cb_pen * dan_pen * prec, sw.element_name, sw))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return tuple(sw for _, _, sw in scored[: max(1, limit)])
