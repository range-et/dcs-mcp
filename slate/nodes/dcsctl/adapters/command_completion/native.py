def native(store: ChatStore, chat: str, request: str) -> str:
    ident, separator, prefix = request.partition("\n")
    if not separator or not re.fullmatch(r"[0-9-]{1,64}", ident):
        raise ValueError("Invalid completion request.")
    return ident + "\n" + "\n".join(suggest(store, chat, prefix))
