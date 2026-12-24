def write(self, ident: str, text: str) -> None:
    if not re.fullmatch(r"[0-9-]{1,64}", ident):
        raise ValueError("Invalid native reply ID.")
    self.folder.mkdir(parents=True, exist_ok=True)
    body = text.encode("utf-8")[:11900].decode("utf-8", errors="ignore")
    temporary = self.folder / "native-response.tmp"
    temporary.write_text(f"{ident}\n{body}", encoding="utf-8", newline="\n")
    temporary.replace(self.folder / "native-response.txt")
