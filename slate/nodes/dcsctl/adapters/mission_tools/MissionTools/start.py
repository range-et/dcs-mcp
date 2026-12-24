def start(self, mission: str) -> dict[str, Any]:
    self._permission()
    path = Path(mission).resolve()
    briefing = mission_catalog.briefing(path)
    if runtime.running_dcs():
        raise InvalidInputError(
            "DCS already running; stop the owned mission before starting another."
        )
    if not (self.profile / "Scripts/Hooks" / runtime.HOOK_NAME).is_file():
        raise InvalidInputError("Install the current bridge while DCS is closed.")
    install = runtime.find_install()
    started = time.time()
    pid = runtime.launch(install, path)
    self._owner = {"pid": pid, "mission": str(path)}
    try:
        self._owner.update(started=started, sha256=briefing["sha256"], briefing=briefing)
        with _action_lock(self.store.path.parent):
            _atomic(self.owner_path, json.dumps(self._owner).encode("utf-8"))
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            if self.stop.wait(1):
                raise InterruptedError("Mission loading cancelled.")
            status = runtime.bridge_status(self.profile)
            if (
                status.get("phase") == "simulation"
                and status.get("aircraft")
                and runtime.status_mtime_ns(self.profile) / 1e9 >= started
            ):
                return {"status": "cockpit_loaded", "simulator": status, "briefing": briefing}
        raise InvalidInputError("Mission load timed out.")
    except BaseException:
        self.close()
        raise
