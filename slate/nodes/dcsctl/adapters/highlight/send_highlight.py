def send_highlight(profile: Path, highlight_id: int, element_name: str) -> int:
    wire_arg = validate_highlight_target(highlight_id, element_name)
    return runtime.send_request(profile, f"highlight {wire_arg}")
