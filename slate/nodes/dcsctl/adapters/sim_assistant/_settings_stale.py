def _settings_stale(store: ChatStore, settings: ChatSettings) -> bool:
    current = store.settings()
    modified = current.model_copy(
        update={'auto_countermeasures': settings.auto_countermeasures,
                'auto_engine_management': settings.auto_engine_management}
    )
    return bool(modified != settings)
