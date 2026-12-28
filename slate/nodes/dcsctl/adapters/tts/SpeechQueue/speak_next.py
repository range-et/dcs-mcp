def speak_next(self) -> str:
    with self._play_lock:
        with self._lock:
            if self.muted or not self._items:
                return ''
            head, self._items = self._items[0], self._items[1:]
            backend = self.backend
            targets = (backend, getattr(backend, '_fallback', None))
            for b in targets:
                clear_fn = getattr(getattr(b, '_cancel', None), 'clear', None)
                set_fn = getattr(getattr(b, '_cancel_armed', None), 'set', None)
                if callable(clear_fn) and callable(set_fn):
                    clear_fn()
                    set_fn()
        try:
            backend.speak(head.text)
        finally:
            for b in targets:
                clr = getattr(getattr(b, '_cancel_armed', None), 'clear', None)
                if callable(clr):
                    clr()
    return head.text
