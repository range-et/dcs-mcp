def parse_diff_lua_removals(diff_data: dict[str, Any], device_name: str) -> dict[str, tuple[str, ...]]:
    result: dict[str, tuple[str, ...]] = {}
    for section in ('keyDiffs', 'axisDiffs'):
        raw_sec = diff_data.get(section)
        if not isinstance(raw_sec, dict):
            continue
        for entry in raw_sec.values():
            if not isinstance(entry, dict):
                continue
            name = entry.get('name')
            removed = entry.get('removed')
            if not isinstance(name, str) or not name.strip() or not removed:
                continue
            items = list(removed.values()) if isinstance(removed, dict) else (removed if isinstance(removed, list) else [])
            combos: list[str] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = item.get('key')
                if not isinstance(key, str) or not key:
                    continue
                ref_raw = item.get('reformers')
                refs: tuple[str, ...] = tuple(str(x) for x in ref_raw) if isinstance(ref_raw, list) else (
                    tuple(str(x) for x in ref_raw.values()) if isinstance(ref_raw, dict) else ()
                )
                c = format_combo(key, refs, device_name)
                if c and c not in combos:
                    combos.append(c)
            if combos:
                norm = ' '.join(name.lower().split())
                prev = list(result.get(norm, ()))
                result[norm] = tuple(prev + [x for x in combos if x not in prev])
    return result
