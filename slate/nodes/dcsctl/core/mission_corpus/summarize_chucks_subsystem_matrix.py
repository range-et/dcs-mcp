def summarize_chucks_subsystem_matrix(
    cases: tuple[SubsystemTestCase, ...],
) -> dict[str, Any]:
    by_sim: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    by_subsystem: dict[str, int] = {}
    for c in cases:
        by_sim[c.sim] = by_sim.get(c.sim, 0) + 1
        by_kind[c.expect_kind] = by_kind.get(c.expect_kind, 0) + 1
        by_subsystem[c.subsystem] = by_subsystem.get(c.subsystem, 0) + 1
    profiles = len({(c.sim, c.aircraft) for c in cases})
    return {
        'total': len(cases),
        'profiles': profiles,
        'subsystems': len(by_subsystem),
        'by_sim': by_sim,
        'by_kind': by_kind,
        'by_subsystem': by_subsystem,
    }
