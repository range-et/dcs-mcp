def format_world_context(
    assessment: PhaseAssessment,
    trend: TrendSummary,
    cockpit_alerts: tuple[str, ...] = (),
) -> str:
    if assessment.phase == 'offline':
        return ''
    lines = [f'{assessment.summary} {assessment.guidance}'.strip()]
    if trend.sample_count >= 2:
        parts: list[str] = []
        if trend.ias_delta_kt is not None:
            parts.append(f'IAS {trend.ias_delta_kt:+.0f} kt')
        if trend.agl_delta_ft is not None:
            parts.append(f'AGL {trend.agl_delta_ft:+.0f} ft')
        if trend.pitch_deg is not None:
            p_d = f' ({trend.pitch_delta_deg:+.0f})' if trend.pitch_delta_deg is not None else ''
            parts.append(f'pitch {trend.pitch_deg:.0f} deg{p_d}')
        if trend.bandit_range_delta_nm is not None:
            parts.append(f'bandit {trend.bandit_range_delta_nm:+.1f} NM')
        if parts:
            lines.append(f'Trend ({trend.window_s:.0f}s): ' + ', '.join(parts) + '.')
    if trend.envelope_warning:
        lines.append(f'Envelope warning: {trend.envelope_warning}')
    alerts = [a.strip() for a in cockpit_alerts if a.strip()][:8]
    if alerts:
        lines.append('Cockpit state/alerts: ' + '; '.join(alerts) + '.')
    return '\n'.join(lines)
