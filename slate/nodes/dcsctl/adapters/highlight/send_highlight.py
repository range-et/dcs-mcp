def send_highlight(profile: Path, highlight_id: int, element_name: str) -> int:
    wire_arg = validate_highlight_target(highlight_id, element_name)
    seq, after = runtime.send_locked_request(profile, f'highlight {wire_arg}', wait_timeout=1.5)
    if not after:
        raise IoError('DCS bridge did not acknowledge 3D cockpit highlight request.')
    last = str(after.get('last', ''))
    if last.lower().startswith('rejected:'):
        raise InvalidInputError(last)
    return seq
