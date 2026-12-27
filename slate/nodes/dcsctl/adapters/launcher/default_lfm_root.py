def default_lfm_root() -> Path:
    override = os.environ.get('LFM_ROOT', '').strip()
    if override:
        return Path(override)
    return local_data_dir('lfm')
