def write_hud(
    self, banner_id: str, ttl_seconds: int, tone: HudTone, title: str, body: str
) -> None:
    wire = format_hud_wire(banner_id, ttl_seconds, tone, title, body)
    self.folder.mkdir(parents=True, exist_ok=True)
    temporary = self.folder / 'hud-banner.tmp'
    temporary.write_text(wire, encoding='utf-8', newline='\n')
    temporary.replace(self.folder / 'hud-banner.txt')
