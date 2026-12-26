def summarize_corpus_entry(
    spec: ScenarioSpec, verdict: CorpusVerdict, prompts: tuple[str, ...]
) -> dict[str, object]:
    return {
        'seed': spec.seed,
        'keep': verdict.keep,
        'score': verdict.score,
        'category': verdict.category,
        'reason': verdict.reason,
        'tags': list(verdict.tags),
        'aircraft': spec.aircraft,
        'situation': spec.situation,
        'start_mode': spec.start_mode,
        'weather': spec.weather,
        'time_of_day': spec.time_of_day,
        'use_carrier': spec.use_carrier,
        'bandit_aircraft': spec.bandit_aircraft,
        'prompts': list(prompts) if verdict.keep else []
    }
