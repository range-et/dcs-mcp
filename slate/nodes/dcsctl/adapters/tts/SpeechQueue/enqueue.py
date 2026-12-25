def enqueue(self, text: str, priority: SpeechPriority = "routine") -> int:
    with self._lock:
        if self.muted:
            return len(self._items)
        self._items = enqueue_utterance(self._items, text, priority)
        return len(self._items)
