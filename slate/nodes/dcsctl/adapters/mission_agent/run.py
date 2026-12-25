def run(  # noqa: PLR0913, PLR0917
    store: ChatStore,
    goal: str,
    model: str,
    output: Path,
    limits: AgentLimits,
    stop: threading.Event | None = None,
) -> dict[str, Any]:
    key = credentials.load(store.path.parent)
    if not key:
        raise InvalidInputError("Configure OpenRouter before starting an agent mission.")
    if output.exists():
        raise InvalidInputError("Choose a new run log; existing evidence is never overwritten.")
    tools = mission_tools.MissionTools(store, stop)
    recorder = Recorder(output, key)
    done = threading.Event()
    sampler = threading.Thread(target=_record_flight, args=(tools, recorder, done), daemon=True)
    settings = store.settings()
    recorder.append(
        "run_start",
        {
            "model": model,
            "goal": goal,
            "limits": limits.model_dump(),
            "source_sha256": _source_hashes(),
        },
    )
    sampler.start()
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": goal}]
    result: dict[str, Any] = {"outcome": "limit_reached", "verification": "not_completed"}
    started = time.monotonic()
    deadline = threading.Timer(limits.max_seconds, tools.stop.set)
    deadline.daemon = True
    deadline.start()
    try:
        result = _loop_steps(
            store, settings, tools, recorder, model, key, limits, started, messages
        )
    except (DcsctlError, OSError, ValueError, KeyError, TypeError, InterruptedError) as exc:
        result = {"outcome": "failed", "error": str(exc)}
    finally:
        deadline.cancel()
        try:
            recorder.append("cleanup", tools.close())
        except (DcsctlError, OSError, ValueError) as exc:
            result["agent_outcome"] = result["outcome"]
            result["outcome"] = "failed"
            result["cleanup_error"] = str(exc)
        done.set()
        sampler.join(timeout=3)
        recorder.append("run_end", result)
    return result
