class CatalogAction(StrictModel):
    """An installed tool resolves its identity; the model only supplies its value."""

    source: Literal["native", "axis", "bios", "jester"]
    identifier: str = Field(pattern=r"^[A-Za-z0-9_.-]+$", max_length=200)
    interface: str = Field(max_length=100)
    value: str | int | float | None = None
    label: str = Field(max_length=1000)
