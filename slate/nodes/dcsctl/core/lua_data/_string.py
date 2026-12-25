def _string(text: str) -> str:
    content = text[1:-1]
    result: list[str] = []
    index = 0
    escapes = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "f": "\f",
        "v": "\v",
        "a": "\a",
        "\\": "\\",
        '"': '"',
        "'": "'",
    }
    while index < len(content):
        char = content[index]
        index += 1
        if char != "\\":
            if char in "\r\n":
                raise InvalidInputError("Unescaped newline in Lua string.")
            result.append(char)
            continue
        char = content[index]
        index += 1
        if char in escapes:
            result.append(escapes[char])
        elif char in "\r\n":
            # Lua 5.1 quoted strings permit an escaped physical line ending.
            if char == "\r" and index < len(content) and content[index] == "\n":
                index += 1
            result.append("\n")
        elif char.isascii() and char.isdigit():
            digits = char
            while index < len(content) and len(digits) < 3 and content[index] in "0123456789":
                digits += content[index]
                index += 1
            if int(digits) > 255:
                raise InvalidInputError("Lua decimal escape exceeds 255.")
            result.append(chr(int(digits)))
        else:
            raise InvalidInputError("Unsupported Lua string escape.")
    return "".join(result)
