def redact_secrets(text: str) -> str:
    out = re.sub(r'sk-or-v1-[A-Za-z0-9_-]+', '[REDACTED_KEY]', text)
    out = re.sub(r'sk-[A-Za-z0-9_-]{16,}', '[REDACTED_KEY]', out)
    out = re.sub(r'(?i)bearer\s+[A-Za-z0-9._-]+', 'Bearer [REDACTED_KEY]', out)
    return out
