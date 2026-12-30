def format_gaze_context(
    world_hits: tuple[WorldGazeCandidate, ...],
    switch_hit: SwitchGazeTarget | None = None,
) -> str:
    if not world_hits and switch_hit is None:
        return ""
    world_entries: list[str] = []
    for hit in world_hits[:3]:
        label = hit.unit_type.strip() or hit.name.strip() or "contact"
        details = [hit.coalition, f"{hit.range_nm:.1f} NM", f"{hit.look_deg:.1f} deg off gaze"]
        if hit.alt_ft is not None:
            details.append(f"{round(hit.alt_ft):,} ft")
        if hit.aspect and hit.speed_kt is not None:
            details.append(f"{hit.aspect} {round(hit.speed_kt)} kt")
        elif hit.aspect:
            details.append(hit.aspect)
        elif hit.speed_kt is not None:
            details.append(f"{round(hit.speed_kt)} kt")
        world_entries.append(f"{label} ({', '.join(details)})")
    sw_text = ""
    if switch_hit is not None:
        sw_label = switch_hit.hint.strip() or switch_hit.connector
        sw_text = f"Cockpit switch: {sw_label} ({switch_hit.look_deg:.1f} deg off gaze)"
    if world_entries and sw_text:
        return f"Looking at: {'; '.join(world_entries)}. {sw_text}"
    if world_entries:
        return f"Looking at: {'; '.join(world_entries)}"
    return f"Looking at: {sw_text}"
