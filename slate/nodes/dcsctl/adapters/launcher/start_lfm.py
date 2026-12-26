def start_lfm(server: Path, model: Path, root: Path) -> int:
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    with (root / 'server.stdout.log').open('wb') as out, (root / 'server.stderr.log').open('wb') as err:
        proc = subprocess.Popen(
            [str(server), '-m', str(model), *LFM_ARGS],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            creationflags=flags
        )
    (root / 'server.pid').write_text(str(proc.pid), encoding='utf-8')
    return proc.pid
