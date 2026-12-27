class CorpusVerdict(StrictModel):
    keep: bool
    score: int
    category: str
    reason: str
    tags: tuple[str, ...] = ()
