def read(self) -> tuple[str, str] | None:
    path = self.folder / "native-request.txt"
    if not path.exists():
        return None
    with path.open("rb") as source:
        data = source.read(4067)
    if len(data) > 4066:
        raise ValueError("Native request exceeds size limit.")
    ident, separator, body = data.partition(b"\n")
    request_id = ident.decode("ascii")
    if not separator or not re.fullmatch(r"[0-9-]{1,64}", request_id):
        raise ValueError("Invalid native request ID.")
    if len(body) > 4000:
        raise ValueError("Native request text exceeds size limit.")
    text = body.decode("utf-8").strip()
    if not text:
        raise ValueError("Native request is empty.")
    response = self.folder / "native-response.txt"
    if request_id == self.seen:
        return None
    if not self._claim(request_id):
        self.seen = request_id
        return None
    if response.exists():
        with response.open("rb") as source:
            previous = source.read(65).split(b"\n", 1)[0]
        if previous == ident:
            self.seen = request_id
            return None
    self.seen = request_id
    return request_id, text
