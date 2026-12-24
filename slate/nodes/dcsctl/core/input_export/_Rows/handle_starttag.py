def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
    if tag == "tr":
        self.row = []
    if tag == "td":
        self.cell = ""
