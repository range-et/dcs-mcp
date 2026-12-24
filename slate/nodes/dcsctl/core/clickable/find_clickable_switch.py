def find_clickable_switch(
    switches: tuple[ClickableSwitch, ...], query: str, limit: int = 5
) -> tuple[ClickableSwitch, ...]:
    tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
    if not tokens:
        return ()
    scored: list[tuple[float, ClickableSwitch]] = []
    for sw in switches:
        words = set(re.findall(r"[a-z0-9]+", f"{sw.element_name} {sw.hint}".lower()))
        hits = sum(1.0 for tok in tokens if any(w.startswith(tok) for w in words))
        if hits > 0:
            scored.append((hits / len(tokens), sw))
    scored.sort(key=lambda item: (-item[0], item[1].element_name))
    return tuple(sw for _, sw in scored[: max(1, limit)])
