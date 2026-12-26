def dcs_running() -> bool:
    try:
        return bool(dcs_runtime.running_dcs())
    except (DcsctlError, OSError, ValueError, subprocess.SubprocessError):
        return True
