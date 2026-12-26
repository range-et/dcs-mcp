def _run_powershell(script: str, env: dict[str, str]) -> None:
    subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script], env=env, check=False, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
