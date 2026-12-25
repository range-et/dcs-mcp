def append(self, event: str, data: Any) -> None:
    line = json.dumps({"utc": datetime.now(UTC).isoformat(), "event": event, "data": data})
    if self.secret:
        line = line.replace(self.secret, "[REDACTED]")
    with self.lock, self.path.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
