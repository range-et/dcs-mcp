def _resolve_model_files(self, model_name: str) -> tuple[str, str, str, str] | None:
    base = self._model_dir
    if base is None:
        env_dir = os.environ.get("DCSCTL_SHERPA_MODEL_DIR", "").strip()
        base = (
            Path(env_dir)
            if env_dir
            else (
                Path.home() / "AppData" / "Local" / "dcsctl" / "models" / "stt"
                if sys.platform == "win32"
                else Path.home() / ".local" / "share" / "dcsctl" / "models" / "stt"
            )
        )
    candidates_dirs = [base / model_name]
    if not model_name.startswith("sherpa-"):
        candidates_dirs.extend([base / "sherpa-parakeet", base / "sherpa-zipformer"])
    candidates_dirs.append(base)
    search = next((d for d in candidates_dirs if d.is_dir() and (d / "tokens.txt").is_file()), None)
    if search is None:
        return None
    tokens = search / "tokens.txt"

    def pick(prefix: str) -> Path | None:
        candidates = sorted(
            search.glob(f"{prefix}*.onnx"),
            key=lambda p: (0 if "int8" in p.name.lower() else 1, p.name),
        )
        return candidates[0] if candidates else None

    encoder = pick("encoder")
    decoder = pick("decoder")
    joiner = pick("joiner")
    if encoder is None or decoder is None or joiner is None:
        return None
    return (str(tokens), str(encoder), str(decoder), str(joiner))
