def _build_turn_messages(
    store: ChatStore, chat: str, system: str, text: str
) -> list[dict[str, Any]]:
    live_block = ''
    sys_clean = system
    s_tag, e_tag = '<live_telemetry', '</live_telemetry>'
    if s_tag in system and e_tag in system:
        i0 = system.rindex(s_tag)
        i1 = system.find(e_tag, i0)
        if i1 != -1:
            i1 += len(e_tag)
            live_block = system[i0:i1].strip()
            sys_clean = (system[:i0].rstrip() + '\n' + system[i1:].lstrip()).strip()
    messages: list[dict[str, Any]] = [{'role': 'system', 'content': sys_clean}]
    history = [{'role': r['role'], 'content': r['text'][:3000]} for r in store.messages(chat)[-12:]]
    if history and history[-1] == {'role': 'user', 'content': text[:3000]}:
        history = history[:-1]
    messages.extend(history)
    user_msg = f'{live_block}\n\nPilot: {text[:3000]}' if live_block else text[:3000]
    messages.append({'role': 'user', 'content': user_msg})
    return messages
