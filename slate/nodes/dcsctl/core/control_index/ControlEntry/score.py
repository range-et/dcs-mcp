def score(self, primary: set[str], expanded: set[str]) -> float:
    if not primary and not expanded:
        return 1.0
    norm_lbl = re.sub(r'\bltd/r\b', ' ltdr ', re.sub(r'\ba/p\b', ' ap ', re.sub(r'\ba[-/]a\b', ' aa ', re.sub(r'\ba[-/]g\b', ' ag ', self.label.lower()))))
    label_w = set(re.findall(r'[a-z0-9]+', norm_lbl))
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
    view_words = {'camera', 'view', 'views', 'glance', 'look', 'zoom', 'f2', 'f9', 'f10', 'external', 'flyby', 'chase', 'cockpit'}
    cat_low = self.category.lower()
    is_view = ('camera' in label_w or 'glance' in label_w or cat_low == 'view' or cat_low.startswith('view ')) and not (label_w & {'gun', 'trigger', 'sight'})
    if is_view and not (primary & view_words):
        pts *= 0.25
    return max(0.05, pts + (0.5 if self.bindings else 0.0) - (0.5 if self.unavailable else 0.0))
