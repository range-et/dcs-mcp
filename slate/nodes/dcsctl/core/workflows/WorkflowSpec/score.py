def score(self, primary: set[str], expanded: set[str]) -> float:
    if not primary and not expanded:
        return 1.0
    id_words = set(re.findall(r'[a-z0-9]+', self.workflow_id.lower()))
    title_words = set(re.findall(r'[a-z0-9]+', (self.title + ' ' + ' '.join(self.tags)).lower()))
    sum_words = set(re.findall(r'[a-z0-9]+', self.summary.lower()))
    pts = 0.0
    for tok in primary:
        if any(w.startswith(tok) for w in id_words):
            pts += 6.0
        elif any(w.startswith(tok) for w in title_words):
            pts += 4.0
        elif any(w.startswith(tok) for w in sum_words):
            pts += 1.5
    for tok in (expanded - primary):
        if any(w.startswith(tok) for w in (id_words | title_words)):
            pts += 2.0
    return pts
