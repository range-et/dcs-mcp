def warm(self) -> bool:
    assets = self._resolve_assets()
    if assets is None:
        return False
    try:
        kokoro_mod = importlib.import_module('kokoro_onnx')
        with self._lock:
            if self._engine is None:
                self._engine = kokoro_mod.Kokoro(str(assets[0]), str(assets[1]))
        return True
    except Exception:
        return False
