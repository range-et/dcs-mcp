def close(self) -> dict[str, Any]:
    # Cleanup remains permitted after cancellation; only the owned process is touched.
    if self._owner is None and not self.owner_path.exists():
        return {"status": "no_owned_mission"}
    owner = self._owner
    if owner is None:
        owner = json.loads(self.owner_path.read_text(encoding="utf-8"))

    def owned() -> bool:
        return any(
            p.pid == owner["pid"] and owner["mission"].casefold() in p.command_line.casefold()
            for p in runtime.running_dcs()
        )

    if owned():
        try:
            runtime.send_request(self.profile, "quit")
        except (OSError, InvalidInputError):
            runtime.request_window_close(owner["pid"])
        if not runtime.wait_for(lambda: not owned(), 90, 1):
            runtime.request_window_close(owner["pid"])
            if not runtime.wait_for(lambda: not owned(), 30, 1):
                raise InvalidInputError("Owned DCS process did not close gracefully.")
    # Other clients can replace this record while we wait for our process to exit.
    # Serialize comparison/removal with publication, and never remove their record.
    status = "closed"
    with _action_lock(self.store.path.parent):
        if self.owner_path.exists():
            try:
                same_owner = json.loads(self.owner_path.read_bytes()) == owner
            except ValueError:
                same_owner = False
            if same_owner:
                self.owner_path.unlink()
            else:
                status = "ownership_changed"
    self._owner = None
    return {"status": status, "pid": owner["pid"]}
