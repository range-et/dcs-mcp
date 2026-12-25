def _reject(self) -> bool:
    self.rejected_frames += 1
    self._frame.clear()
    self._synced = False
    return True
