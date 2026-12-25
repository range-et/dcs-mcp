def names(labels: list[str]) -> tuple[str, ...]:
    result = set()
    for label in labels:
        words = re.findall(r"[a-z0-9]+", label.lower())
        for start in range(len(words)):
            for end in range(start + 1, len(words) + 1):
                result.add(" ".join(words[start:end]))
    return tuple(sorted(result, key=lambda value: (len(value.split()), len(value), value)))
