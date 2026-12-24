def handle_data(self, data: str) -> None:
    if self.cell is not None:
        self.cell += data
