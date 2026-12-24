def parse_default_lua_bindings(lua_text: str) -> dict[str, tuple[str, ...]]:
    result: dict[str, tuple[str, ...]] = {}
    for line in lua_text.splitlines():
        cmd, combos = parse_default_lua_line(line)
        if cmd and combos:
            if cmd in result:
                existing = list(result[cmd])
                for c in combos:
                    if c not in existing:
                        existing.append(c)
                result[cmd] = tuple(existing)
            else:
                result[cmd] = combos
    return result
