def handle_endtag(self, tag: str) -> None:
    if tag == "td" and self.cell is not None:
        self.row.append(self.cell.strip())
        self.cell = None
    if tag == "tr" and len(self.row) == 4:
        self.rows.append(self.row)
