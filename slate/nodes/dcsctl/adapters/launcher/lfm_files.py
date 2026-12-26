def lfm_files(root: Path) -> tuple[Path, Path] | None:
    servers = sorted(root.glob('*/llama-server.exe'))
    models = sorted(root.glob('*.gguf'))
    if servers and models:
        return servers[-1], models[0]
    return None
