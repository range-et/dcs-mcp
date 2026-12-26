def gate_step(state: GateState, rms: float) -> tuple[GateState, GateEvent]:
    threshold = max(GATE_MIN_RMS, state.floor * GATE_RATIO)
    loud = rms >= threshold

    if not state.active:
        if loud:
            return GateState(floor=state.floor, active=True, speech=1, silence=0, frames=1), 'start'
        return state.model_copy(update={'floor': state.floor * 0.95 + rms * 0.05}), 'none'

    frames = state.frames + 1
    speech = state.speech + 1 if loud else state.speech
    silence = 0 if loud else state.silence + 1

    if frames >= GATE_MAX_FRAMES:
        return GateState(floor=max(state.floor, rms)), 'drop'

    if silence >= GATE_HANG_FRAMES:
        return GateState(floor=state.floor), 'end' if speech >= GATE_MIN_SPEECH_FRAMES else 'drop'

    return GateState(floor=state.floor, active=True, speech=speech, silence=silence, frames=frames), 'none'
