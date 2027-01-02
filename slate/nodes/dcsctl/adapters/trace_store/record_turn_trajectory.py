def record_turn_trajectory(store: ChatStore, payload: dict[str, Any]) -> Path | None:
    now = time.time()
    dt = datetime.fromtimestamp(now, tz=UTC)
    day = dt.strftime('%Y-%m-%d')
    iso_ts = dt.strftime('%Y-%m-%dT%H:%M:%SZ')
    entry = {
        'schema_version': 1,
        'ts': round(now, 3),
        'iso_ts': iso_ts,
        **payload,
        'outcome': classify_trace_outcome(str(payload.get('reply', '')))
    }
    line = redact_secrets(json.dumps(entry, ensure_ascii=False, default=str)) + '\n'
    folder = store.path.parent / 'trajectories'
    out_path = folder / f'turns-{day}.jsonl'
    try:
        with _TRAJ_LOCK:
            folder.mkdir(parents=True, exist_ok=True)
            with out_path.open('a', encoding='utf-8') as fh:
                fh.write(line)
        return out_path
    except OSError:
        return None
