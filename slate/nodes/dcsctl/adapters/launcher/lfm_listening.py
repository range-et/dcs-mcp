def lfm_listening(timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((LFM_HOST, LFM_PORT), timeout=timeout):
            return True
    except OSError:
        return False
