class SpeechUtterance(StrictModel):
    text: str
    priority: SpeechPriority = "routine"
