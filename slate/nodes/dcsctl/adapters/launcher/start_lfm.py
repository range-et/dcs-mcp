def start_lfm(server: Path, model: Path, root: Path, timeout: float = 60.0) -> int:
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    log = root / 'server.stderr.log'
    pid_file = root / 'server.pid'
    with (root / 'server.stdout.log').open('wb') as out, log.open('wb') as err:
        proc = subprocess.Popen(
            [str(server), '-m', str(model), *LFM_ARGS],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            creationflags=flags
        )
        pid_file.write_text(str(proc.pid), encoding='utf-8')
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            code = proc.poll()
            if code is not None:
                pid_file.unlink(missing_ok=True)
                raise OSError(f'server exited with code {code}; see {log}')
            if lfm_ready():
                return proc.pid
            time.sleep(0.25)
        proc.kill()
        pid_file.unlink(missing_ok=True)
        raise OSError(f'server did not answer within {timeout:g} s; see {log}')
