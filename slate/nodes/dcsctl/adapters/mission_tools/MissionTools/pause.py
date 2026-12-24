def pause(self, paused: bool) -> dict[str, Any]:
    self._permission()
    state = dcs_tools.identity(self.profile)
    command = "pause" if paused else "unpause"
    from dcsctl.adapters.actions import _action_lock  # noqa: PLC0415
    from dcsctl.adapters.native_commands import _wait  # noqa: PLC0415

    with _action_lock(self.profile):
        sequence = runtime.send_request(
            self.profile, command, expected_session=state["session"]
        )
        result = _wait(
            self.profile, state["session"], sequence, command + " accepted", self.stop
        )
    return {"result": result, "paused": paused}
