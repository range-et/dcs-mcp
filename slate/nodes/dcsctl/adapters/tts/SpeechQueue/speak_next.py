def speak_next(self) -> str:
    with self._play_lock:
        with self._lock:
            if self.muted or not self._items:
                return ''
            head, self._items = self._items[0], self._items[1:]
            clear_fn = getattr(getattr(self.backend, '_cancel', None), 'clear', None)
            set_fn = getattr(getattr(self.backend, '_cancel_armed', None), 'set', None)
            if callable(clear_fn) and callable(set_fn):
                clear_fn()
                set_fn()
        self.backend.speak(head.text)
        return head.text
