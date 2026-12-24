def score(self, primary: set[str], expanded: set[str]) -> float:
    if not primary and not expanded:
        return 1.0

    label_w = set(re.findall(r'[a-z0-9]+', self.label.lower()))
    meta_w = set(re.findall(r'[a-z0-9]+', (self.category + ' ' + self.identifier + ' ' + ' '.join(self.bindings)).lower()))

    pts = 0.0

    for tok in primary:
        if any(w.startswith(tok) for w in label_w):
            pts += 4.0
        elif any(w.startswith(tok) for w in meta_w):
            pts += 2.0

    for tok in (expanded - primary):
        if not any(tok.startswith(p) for p in primary) and any(w.startswith(tok) for w in (label_w | meta_w)):
            pts += 1.5

    if pts == 0.0:
        return 0.0

    bonus = 0.5 if self.bindings else 0.0
    penalty = 0.5 if self.unavailable else 0.0
    return max(0.05, pts + bonus - penalty)
