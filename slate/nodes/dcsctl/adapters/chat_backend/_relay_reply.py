def _relay_reply(store: ChatStore, chat: str, text: str, stop: threading.Event) -> str:
    ident = store.enqueue(chat, text)
    try:
        while not stop.wait(0.4):
            reply = store.receive(ident)
            if reply is not None:
                return reply
        raise InterruptedError("Request cancelled.")
    finally:
        store.cancel(ident)
