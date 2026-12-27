def _resolve_assets(self) -> tuple[Path, Path] | None:
    for model_name, voices_name in KOKORO_ASSET_PAIRS:
        mp = self.model_dir / model_name
        vp = self.model_dir / voices_name
        if mp.is_file() and vp.is_file():
            return mp, vp
    return None
