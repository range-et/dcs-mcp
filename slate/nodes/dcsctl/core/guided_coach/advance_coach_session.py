def advance_coach_session(coach: CoachSession) -> CoachSession:
    if coach.completed or coach.current_index + 1 >= len(coach.steps):
        return coach.model_copy(update={'current_index': len(coach.steps), 'completed': True})
    return coach.model_copy(update={'current_index': coach.current_index + 1, 'completed': False})
