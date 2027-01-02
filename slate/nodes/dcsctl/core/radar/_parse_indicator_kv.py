def _parse_indicator_kv(text: str) -> tuple[dict[str, str], int]:
    kv: dict[str, str] = {}
    tid_tgts = 0
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith('[') or ('=' not in line and ':' not in line):
            continue
        if '=' in line:
            k, v = line.split('=', 1)
        else:
            k, v = line.split(':', 1)
        k, v = k.strip(), v.strip()
        if k in ('session', 'aircraft', 'model_time'):
            continue
        if k.startswith("TID_tgt_"):
            tail = k[8:]
            if tail.isdigit() and 1 <= int(tail) <= 24:
                tid_tgts += 1
        if k != 'Range_Scale_Value' or k not in kv:
            kv[k] = v
    return (kv, tid_tgts)
