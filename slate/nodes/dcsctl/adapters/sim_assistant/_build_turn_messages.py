def _build_turn_messages(
    store: ChatStore, chat: str, system: str, text: str
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{'role': 'system', 'content': system}]
    history = [{'role': r['role'], 'content': r['text'][:3000]} for r in store.messages(chat)[-12:]]
    messages.extend(history)
    if not history or history[-1] != {'role': 'user', 'content': text[:3000]}:
        messages.append({'role': 'user', 'content': text[:3000]})
    return messages
