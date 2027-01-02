def _settings_stale(store: ChatStore, settings: ChatSettings) -> bool:
    cur = store.settings()
    return bool(
        cur.model_copy(
            update={
                'auto_countermeasures': settings.auto_countermeasures,
                'auto_engine_management': settings.auto_engine_management,
                'teaching_mode': settings.teaching_mode,
            }
        ) != settings
    )
