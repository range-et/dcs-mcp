def _run_powershell(script: str, env: dict[str, str]) -> None:
    flags = int(getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
            env=env, check=False, timeout=15,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags
        )
    except (subprocess.TimeoutExpired, OSError):
        return
