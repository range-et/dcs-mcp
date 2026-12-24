def speak_next(self) -> str:
    with self._play_lock:
        with self._lock:
            if self.muted or not self._items:
                return ""
            head, self._items = self._items[0], self._items[1:]
        self.backend.speak(head.text)
        return head.text
