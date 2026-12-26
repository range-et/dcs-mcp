def packaged_hook(kind: HookKind) -> bytes:
    return files('dcsctl').joinpath('lua', HOOK_FILES[kind]).read_bytes()
