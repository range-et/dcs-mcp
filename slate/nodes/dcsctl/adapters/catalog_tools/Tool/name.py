@property
def name(self) -> str:
    label = re.sub(r"[^a-z0-9]+", "_", self.label.lower()).strip("_")[:40]
    return self.alias or f"{self.source}_{label}_{self.interface}"
