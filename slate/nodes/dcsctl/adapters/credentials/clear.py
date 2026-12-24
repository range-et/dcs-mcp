def clear(home: Path) -> None:
    providers_json = home / "providers.json"
    providers_tmp = home / "providers.tmp"
    if providers_json.exists():
        providers_json.unlink(missing_ok=True)
    if providers_tmp.exists():
        providers_tmp.unlink(missing_ok=True)
