def format_world_context(
    assessment: PhaseAssessment,
    trend: TrendSummary,
    cockpit_alerts: tuple[str, ...] = (),
) -> str:
    if assessment.phase == 'offline':
        return ''
    lines = [f'{assessment.summary} {assessment.guidance}'.strip()]
    if trend.sample_count >= 2:
        parts = [f'IAS {trend.ias_delta_kt:+.0f} kt', f'AGL {trend.agl_delta_ft:+.0f} ft']
        if trend.pitch_deg is not None:
            parts.append(f'pitch {trend.pitch_deg:.0f} deg ({trend.pitch_delta_deg:+.0f})')
        lines.append(f'Trend ({trend.window_s:.0f}s): ' + ', '.join(parts) + '.')
    if trend.envelope_warning:
        lines.append(f'Envelope warning: {trend.envelope_warning}')
    alerts = [a.strip() for a in cockpit_alerts if a.strip()][:8]
    if alerts:
        lines.append('Cockpit state/alerts: ' + '; '.join(alerts) + '.')
    return '\n'.join(lines)
