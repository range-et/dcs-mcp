class LaunchCheck(StrictModel):
    name: str
    status: Literal["ok", "fail", "info"]
    detail: str
