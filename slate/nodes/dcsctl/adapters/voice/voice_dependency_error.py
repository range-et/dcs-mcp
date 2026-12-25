def voice_dependency_error() -> str | None:
    """Return an install hint if optional voice packages are missing, else None."""
    missing = [
        pkg
        for pkg in ("sounddevice", "faster_whisper")
        if importlib.util.find_spec(pkg) is None
    ]
    if missing:
        return f"{VOICE_INSTALL_HINT} (missing: {', '.join(missing)})"
    return None
