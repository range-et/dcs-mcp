def __init__(self) -> None:
    super().__init__(convert_charrefs=True)
    self.rows: list[list[str]] = []
    self.row: list[str] = []
    self.cell: str | None = None
