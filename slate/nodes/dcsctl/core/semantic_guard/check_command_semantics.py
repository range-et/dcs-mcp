def check_command_semantics(user_text: str, control_label: str, control_interface: str) -> str:
    # Check for questions or negated actions
    if is_question_or_negated_action(user_text):
        return "question_or_negated"

    text = user_text.lower().strip()
    label = control_label.lower()

    # Block flap mode mismatch: 'flap' + extra mode word whose 4-char prefix not in control_label
    flap_match = re.search(r'\bflap(?:s)?\b', text)
    if flap_match:
        # Extract words after 'flap' or 'flaps'
        after_flap = text[flap_match.end():].strip()
        mode_words = ['combat', 'copmbat', 'takeoff', 'auto', 'landing', 'approach', 'take-off']
        for word in mode_words:
            if word in after_flap:
                prefix4 = word[:4]
                if prefix4 not in label:
                    return "flap_mode_mismatch"

    # Block opposite directions
    up_terms = ['up', 'raise', 'retract']
    down_terms = ['down', 'lower', 'extend']

    has_up = any(term in text for term in up_terms)
    has_down = any(term in text for term in down_terms)

    label_has_up = any(term in label for term in up_terms)
    label_has_down = any(term in label for term in down_terms)

    if has_up and label_has_down:
        return "opposite_direction"
    if has_down and label_has_up:
        return "opposite_direction"

    # Permit toggle/cycle controls for on/off requests
    if control_interface == 'bind' and ('on' in text or 'off' in text):
        return ''

    return ''
