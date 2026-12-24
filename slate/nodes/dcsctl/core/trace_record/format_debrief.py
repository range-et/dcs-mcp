def format_debrief(traces: list[dict[str, Any]], feedbacks: list[dict[str, Any]]) -> str:
    if not traces:
        return 'No recorded requests in this chat yet.'

    counts: dict[str, int] = {}
    for t in traces:
        oc = str(t.get('outcome', 'ok'))
        counts[oc] = counts.get(oc, 0) + 1

    summary = ', '.join(f'{k}={v}' for k, v in sorted(counts.items()))
    lines = [f'Debrief: {len(traces)} request(s) ({summary}), {len(feedbacks)} pilot feedback item(s).']

    if feedbacks:
        lines.append('Pilot feedback:')
        for fb in feedbacks[-15:]:
            note = f" — {fb['note']}" if fb.get('note') else ''
            lines.append(f"- [{fb['verdict']}] {fb['request_id']} ({fb.get('aircraft', 'offline')}): '{fb.get('utterance', '')[:50]}'{note}")

    lines.append('Recent requests:')
    for t in traces[-10:]:
        lines.append(f"- {t['id']} [{t.get('route', 'chat')}/{t.get('outcome', 'ok')}] ({t.get('aircraft', 'offline')}): '{str(t.get('utterance', ''))[:50]}'")

    return '\n'.join(lines)
