def clear_highlight(profile: Path, highlight_id: int) -> int:
    if not 1 <= highlight_id <= 99:
        raise InvalidInputError("Highlight ID must be between 1 and 99.")
    return runtime.send_request(profile, f"unhighlight {highlight_id}")
