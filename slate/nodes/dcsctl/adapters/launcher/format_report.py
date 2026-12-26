def format_report(checks: list[LaunchCheck]) -> str:
    tags = {'ok': 'ok', 'fail': '!!', 'info': '--'}
    lines = [f'[{tags[c.status]}] {c.name}: {c.detail}' for c in checks]
    fails = sum(1 for c in checks if c.status == 'fail')
    lines.append('Ready.' if fails == 0 else f'{fails} problem(s) need attention.')
    return '\n'.join(lines)
