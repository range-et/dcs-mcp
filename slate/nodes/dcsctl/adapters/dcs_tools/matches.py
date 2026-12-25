def matches(label: str, query: str) -> bool:
    return all(any(word.startswith(part) for word in words(label)) for part in words(query))
