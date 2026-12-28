def _run_powershell(
    script: str,
    env: dict[str, str],
    cancel: threading.Event | None = None,
    active_procs: list[Any] | None = None,
) -> bool:
    if cancel is not None and cancel.is_set():
        return False
    flags = int(getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    proc: Any = None
    try:
        proc = subprocess.Popen(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags
        )
        if active_procs is not None:
            active_procs.append(proc)
        deadline = time.monotonic() + 15.0
        while proc.poll() is None:
            if (cancel is not None and cancel.is_set()) or time.monotonic() >= deadline:
                with contextlib.suppress(OSError):
                    proc.terminate()
                return False
            if cancel is not None:
                cancel.wait(0.02)
            else:
                time.sleep(0.02)
        return int(proc.returncode or 0) == 0
    except OSError:
        return False
    finally:
        if active_procs is not None and proc is not None and proc in active_procs:
            active_procs.remove(proc)
