def enqueue_utterance(
    queue: tuple[SpeechUtterance, ...],
    text: str,
    priority: SpeechPriority = "routine",
) -> tuple[SpeechUtterance, ...]:
    spoken = sanitize_for_speech(text)
    if not spoken:
        return queue
    item = SpeechUtterance(text=spoken, priority=priority)
    if priority == "urgent":
        return (item, *queue)[:MAX_SPEECH_QUEUE]
    return (*queue, item)[-MAX_SPEECH_QUEUE:]
