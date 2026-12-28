class CommandBranch(StrictModel):
    """One domain branch in Joker's overlapping command tree with matching command count."""

    branch_id: CommandBranchId
    description: str
    count: int = 0
